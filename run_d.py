#!/usr/bin/env python3
"""run_d.py — D serisi sürücüsü (PRD: docs/prd-d-serisi.md).

Tek atış probe'lar: her hücre = bir madde × bir reasoning seviyesi, bağımsız
hermes çağrısı (bench profili, --ignore-rules s0, temp 0 profil ayarında).

Modlar:
  --gate   D0 kapısı: Kol A'nın 4 maddesi × {low, medium, max}; geçme:
           medyan(max)/max(medyan(low),50) ≥ 3.0 VE max kolumda finish=length yok.
  --scan   D1 ilk tarama: 6 madde × 5 seviye × n (n=1 → yalnız duman+eleme).
  --selftest  puanlama/gate saf fonksiyonları + items altınları (ağ/hermes yok).

Hücre kaydı (D2 şeması, PRD madde 4): cells.jsonl — dogruluk, reasoning_hacim,
olcum_yontemi (token|char), prefix_cache_orani, finish, butce_yetersiz, seed,
tekrar_no, icerik_karakter, sure_sec, cost_usd, censored, arac_kullandi.
usage.reasoning_tokens OKUNMAZ (yerelde 0 gelir) — hacim metinden sayılır.
"""

import argparse
import json
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata

import runner as bench
import telemetry

HERE = os.path.dirname(os.path.abspath(__file__))
ITEMS = os.path.join(HERE, "probes", "d_series", "items.json")
RESULTS = os.path.join(HERE, "results")

SEED = 0
API_CEILING = 600.0     # PRD madde 3: API'de 600 s
LOCAL_CEILING = 1200.0  # öneri 1200 s; koşudan önce model başına sabitlenir, tüm seviyelerde aynı


# ---------------------------------------------------------------- yardımcılar

def _norm(s):
    s = str(s).lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).replace("ı", "i")
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- puanlama (saf)

_NUM_RE = re.compile(r"-?\d[\d.,]*")


def _parse_num(raw):
    """TR/EN sayı biçimlerini tek float'a indir."""
    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "," in raw:
        tail = raw.split(",")[-1]
        raw = raw.replace(",", ".") if len(tail) in (1, 2) else raw.replace(",", "")
    elif "." in raw:
        parts = raw.split(".")
        if len(parts[-1]) == 3 and len(parts[0].lstrip("-")) <= 3:
            raw = raw.replace(".", "")  # 1.234 → binlik ayıracı
    try:
        return float(raw)
    except ValueError:
        return None


def extract_number(text):
    """Önce son satırdaki son sayı; yoksa metnin sonundaki son sayı."""
    if not text:
        return None
    lines = [l for l in text.strip().splitlines() if l.strip()]
    scopes = ([lines[-1]] if lines else []) + [text]
    for scope in scopes:
        nums = _NUM_RE.findall(scope)
        if nums:
            v = _parse_num(nums[-1])
            if v is not None:
                return v
    return None


def score_numeric(answer, gold, tolerance=0.005):
    v = extract_number(answer)
    if v is None:
        return 0.0, "sayı bulunamadı"
    if abs(v - float(gold)) <= tolerance:
        return 1.0, "doğru"
    return 0.0, f"yanlış değer ({v} != {gold})"


def score_iki_parca(answer, gold):
    """A2: ÇELİŞKİ: K# + SIRA: ABC — ikisi doğru 1, biri 0.5, hiçbiri 0."""
    t = _norm(answer or "")
    celik = str(gold["celiskili"]).lstrip("kK").lower()
    sira = str(gold["sira"]).lower()
    c_ok, s_ok = False, False
    m_c = re.search(r"celisk[iai]?\w*\s*[:\-]?\s*k?(\d)\b", t)
    knums = set(re.findall(r"\bk(\d)\b", t))
    if m_c and m_c.group(1) == celik:
        c_ok = True
    elif len(knums) == 1 and celik in knums:
        c_ok = True
    m_s = re.search(r"s[ıi]ra\s*[:\-]?\s*([abc]{3})\b", t) or re.search(r"\b([abc]{3})\b", t)
    if m_s and m_s.group(1) == sira:
        s_ok = True
    if c_ok and s_ok:
        return 1.0, "iki parça da doğru"
    if c_ok or s_ok:
        return 0.5, "tek parça doğru"
    return 0.0, "ikisi de yanlış/eksik"


def score_uc_parca(answer, gold):
    """A4: çelişki çiftleri (küme, sırasız) + eksik konu."""
    tn = _norm(answer or "")
    pairs = set()
    for m in re.finditer(r"k(\d+)\s*(?:[,;/+]|\sve\s|\s-\s)\s*k(\d+)", tn):
        a, b = sorted((int(m.group(1)), int(m.group(2))))
        pairs.add((a, b))
    want = set()
    for cift in gold["ciftler"]:
        a, b = sorted((int(str(cift[0]).lstrip("kK")), int(str(cift[1]).lstrip("kK"))))
        want.add((a, b))
    alts = gold.get("eksik_alternaatifler") or [gold["eksik"]]
    eksik_ok = any(_norm(a) in tn for a in alts)
    pairs_ok = pairs == want
    if pairs_ok and eksik_ok:
        return 1.0, "çiftler + eksik doğru"
    if pairs_ok or eksik_ok:
        return 0.5, "yarım (çiftler veya eksik)"
    return 0.0, "yanlış"


def _extract_json_obj(text):
    """İlk dengeli {...} bloğunu parse etmeyi dene."""
    if not text:
        return None
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None


def _fields_match(got, gold):
    if not isinstance(got, dict):
        return False
    for k, v in gold.items():
        if k not in got:
            return False
        gv = got[k]
        if isinstance(v, (int, float)):
            if not isinstance(gv, (int, float)) or abs(float(gv) - float(v)) > 0.005:
                return False
        elif _norm(v) != _norm(gv):
            return False
    return True


def score_json_alan(answer, gold):
    """B1: JSON parse + alan eşleşmesi = 1; parse yok ama değerler substring = 0.5."""
    obj = _extract_json_obj(answer)
    if obj is not None:
        if _fields_match(obj, gold):
            return 1.0, "şema + değerler doğru"
        return 0.0, "JSON var ama alanlar yanlış/eksik"
    tn = _norm(answer or "")
    if all(_norm(str(v)) in tn for v in gold.values()):
        return 0.5, "doğru değerler var ama biçim bozuk (JSON parse edilemedi)"
    return 0.0, "JSON yok ve değerler eksik"


def score_jsonl(answer, gold):
    """B2: JSONL satırları parse + sıra dahil eşleşme = 1; substring fallback 0.5."""
    lines = [l for l in (answer or "").splitlines() if l.strip().startswith("{")]
    rows = []
    for l in lines:
        try:
            rows.append(json.loads(l.strip()))
        except json.JSONDecodeError:
            rows.append(None)
    if rows and all(r is not None for r in rows) and len(rows) == len(gold):
        if all(_fields_match(r, g) for r, g in zip(rows, gold)):
            return 1.0, "JSONL doğru"
        return 0.0, "satırlar var ama içerik yanlış"
    tn = _norm(answer or "")
    if all(_norm(str(v)) in tn for row in gold for v in row.values()):
        return 0.5, "içerik var ama biçim bozuk"
    return 0.0, "JSONL yok"


def score_item(answer, scoring):
    t = scoring["type"]
    if t == "numeric":
        return score_numeric(answer, scoring["gold"], scoring.get("tolerance", 0.005))
    if t == "iki_parca":
        return score_iki_parca(answer, scoring["gold"])
    if t == "uc_parca":
        return score_uc_parca(answer, scoring["gold"])
    if t == "json_alan":
        return score_json_alan(answer, scoring["gold"])
    if t == "jsonl":
        return score_jsonl(answer, scoring["gold"])
    raise ValueError(f"bilinmeyen puanlama: {t}")


# ---------------------------------------------------------------- D0 gate (saf)

def gate_oran(volumes, taban=50.0, esik=3.0):
    """oran = medyan(max) / max(medyan(low), taban); geçme = oran ≥ esik."""
    low = statistics.median(volumes.get("low") or [0])
    high = statistics.median(volumes.get("max") or [0])
    oran = high / max(low, taban)
    return round(oran, 3), oran >= esik


def gate_degerlendir(model, volumes_by_level, finish_by_level, esik=3.0):
    oran, passed_ratio = gate_oran(volumes_by_level, esik=esik)
    max_len = "length" in (finish_by_level.get("max") or [])
    if passed_ratio and not max_len:
        notu = "düğme canlı"
    elif not passed_ratio:
        notu = "no-op şüphesi: oran eşiğin altında"
    else:
        notu = "max kolumda kesik çıktı (finish=length) — bütçe/şablon sorunu"
    return {
        "model": model,
        "esik_oran": esik,
        "hacimler": dict(volumes_by_level),
        "oran": oran,
        "oran_geçti": bool(passed_ratio),
        "max_kolonda_finish_length": bool(max_len),
        "geçti": bool(passed_ratio and not max_len),
        "not": notu,
    }


# ---------------------------------------------------------------- hücre koşusu

def _db_query(db_path, sql, args=()):
    if not db_path or not os.path.exists(db_path):
        return []
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    except Exception:
        return []
    finally:
        con.close()


def _finish_reason(db_path, session_id):
    rows = _db_query(db_path,
                     "SELECT finish_reason FROM messages WHERE session_id=? AND role='assistant' "
                     "ORDER BY id DESC LIMIT 1", (session_id,))
    return rows[0]["finish_reason"] if rows else None


def _reasoning_text(db_path, session_id):
    rows = _db_query(db_path,
                     "SELECT reasoning_content FROM messages WHERE session_id=? AND role='assistant' "
                     "ORDER BY id", (session_id,))
    return "\n".join(r["reasoning_content"] or "" for r in rows)


def _tokenize_probe(base_url):
    """llama.cpp/ninfer tarzı /tokenize uçu varsa True (hacim yöntemi=token)."""
    if not base_url:
        return False
    try:
        import urllib.request
        req = urllib.request.Request(base_url.rstrip("/") + "/tokenize",
                                     data=json.dumps({"content": "test"}).encode(),
                                     headers={"Content-Type": "application/json"})
        r = json.loads(urllib.request.urlopen(req, timeout=10).read())
        return "tokens" in r
    except Exception:
        return False


def _tokenize_text(base_url, text):
    import urllib.request
    req = urllib.request.Request(base_url.rstrip("/") + "/tokenize",
                                 data=json.dumps({"content": text}).encode(),
                                 headers={"Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=20).read())
    return r.get("tokens") or []


def run_cell(model, item, level, run_dir, profile, hermes_bin, ceiling, repeat_no,
             tokenize_ok=False):
    prompt_file = os.path.join(run_dir, "prompts", f"{item['id']}_{level}_r{repeat_no}.txt")
    os.makedirs(os.path.dirname(prompt_file), exist_ok=True)
    with open(prompt_file, "w", encoding="utf-8") as f:
        f.write(item["prompt"] + "\n\n(Yanıtını doğrudan ver; araç kullanma.)")

    work = tempfile.mkdtemp(prefix=f"d_{item['id']}_{level}_")
    cmd = [hermes_bin, "chat", "-p", profile, "--ignore-rules", "--reasoning", level,
           "--query-file", prompt_file]
    cmd += bench._provider_args(model, profile)
    cmd += ["--max-turns", "2", "--run-budget", str(int(ceiling)), "--in", work, "-Q"]

    db_path = os.path.join(bench.profile_home(profile), "state.db")
    t0 = time.time()
    timed_out = False
    try:
        p = subprocess.run(cmd, cwd=work, capture_output=True, text=True,
                           timeout=ceiling + 60)
        out = p.stdout or ""
    except subprocess.TimeoutExpired as e:
        timed_out = True
        raw = e.stdout or ""
        out = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    wall = round(time.time() - t0, 2)

    tel = telemetry.parse_state_db(db_path, workdir=work, cwd=work, wall_time_sec=wall)
    sid = tel.get("session_id")
    finish = "time_abort" if timed_out else (_finish_reason(db_path, sid) or "stop")
    content = tel.get("last_assistant_text") or ""
    reasoning_len = tel.get("reasoning_chars") or 0

    hacim, yontem = reasoning_len, "char"
    if tokenize_ok and model.get("base_url"):
        try:
            toks = _tokenize_text(model["base_url"], _reasoning_text(db_path, sid))
            if toks:
                hacim, yontem = len(toks), "token"
        except Exception:
            pass

    dogruluk, notlar = score_item(content, item["scoring"])
    if timed_out:
        dogruluk, notlar = 0.0, "time_abort (tavan aşıldı)"

    butce_yetersiz = bool(
        finish == "length"
        or (not content.strip() and reasoning_len > 0)
        or tel.get("terminated_by_timeout")
    )
    cell = {
        "model": model["id"], "endpoint": model.get("base_url") or model.get("provider"),
        "seviye": level, "madde": item["id"], "kol": item["kol"],
        "dogruluk": dogruluk, "not": notlar,
        "reasoning_hacim": hacim, "olcum_yontemi": yontem,
        "prefix_cache_orani": tel.get("cache_hit_ratio"),
        "finish": finish, "butce_yetersiz": butce_yetersiz,
        "seed": SEED, "tekrar_no": repeat_no,
        "icerik_karakter": len(content), "sure_sec": wall,
        "icerik_ozet": content[:300],
        "cost_usd": tel.get("cost_usd"), "censored": timed_out,
        "arac_kullandi": bool(tel.get("tool_calls_total")),
        "tur": tel.get("total_turns"),
    }
    shutil.rmtree(work, ignore_errors=True)
    return cell


def load_items():
    with open(ITEMS, encoding="utf-8") as f:
        return json.load(f)


def selftest():
    import gen_d_items
    gen_d_items.selftest()
    assert score_numeric("...\n1444443.39", "1444443.39")[0] == 1.0
    assert score_numeric("Sonuç: 1.444.443,39 TL", "1444443.39")[0] == 1.0
    assert score_numeric("yanlış 123", "1444443.39")[0] == 0.0
    assert score_numeric("", "1")[0] == 0.0
    g2 = {"sira": "ACB", "celiskili": "K4"}
    assert score_iki_parca("ÇELİŞKİ: K4\nSIRA: ACB", g2)[0] == 1.0
    assert score_iki_parca("ÇELİŞKİ: K5\nSIRA: ACB", g2)[0] == 0.5
    assert score_iki_parca("ACB", g2)[0] == 0.5
    assert score_iki_parca("ABC", g2)[0] == 0.0
    g4 = {"ciftler": [["K3", "K9"], ["K5", "K7"]], "eksik": "prim"}
    assert score_uc_parca("ÇİFTLER: K3,K9 ve K5,K7\nEKSİK: prim oranı", g4)[0] == 1.0
    assert score_uc_parca("ÇİFTLER: K9,K3 / K7,K5 — EKSİK: prim", g4)[0] == 1.0
    assert score_uc_parca("ÇİFTLER: K3,K9 ve K5,K7\nEKSİK: başka konu", g4)[0] == 0.5
    assert score_uc_parca("ÇİFTLER: K3,K9\nEKSİK: prim", g4)[0] == 0.5
    assert score_uc_parca("bilmiyorum", g4)[0] == 0.0
    b1 = {"fatura_no": "FTR-2026-0451", "kalem_sayisi": 3}
    assert score_json_alan('{"fatura_no": "FTR-2026-0451", "kalem_sayisi": 3}', b1)[0] == 1.0
    assert score_json_alan('{"fatura_no": "X", "kalem_sayisi": 3}', b1)[0] == 0.0
    assert score_json_alan("fatura_no FTR-2026-0451, kalem sayısı 3 (JSON yazmadım)", b1)[0] == 0.5
    b2 = [{"ad": "Ali Veli", "yas": 34}]
    assert score_jsonl('{"ad": "Ali Veli", "yas": 34}', b2)[0] == 1.0
    assert score_jsonl('ad: Ali Veli, yas: 34', b2)[0] == 0.5
    oran, ok = gate_oran({"low": [10], "max": [400]})
    assert oran == 8.0 and ok
    oran, ok = gate_oran({"low": [0], "max": [100]})
    assert oran == 2.0 and not ok  # taban 50: 100/50 = 2.0 < 3.0
    g = gate_degerlendir("m", {"low": [10], "max": [400]}, {"max": ["length"]})
    assert not g["geçti"] and g["max_kolonda_finish_length"]
    # items bütünlüğü
    data = load_items()
    ids = [it["id"] for it in data["items"]]
    assert ids == ["A1", "A2", "A3", "A4", "B1", "B2"], ids
    kol = {it["id"]: it["kol"] for it in data["items"]}
    assert kol == {"A1": "A", "A2": "A", "A3": "A", "A4": "A", "B1": "B", "B2": "B"}
    print("SELFTEST OK — puanlama + gate + items bütünlüğü")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="deepseek-flash")
    ap.add_argument("--gate", action="store_true", help="D0 kapısı (4 madde × low/medium/max)")
    ap.add_argument("--scan", action="store_true", help="D1 tarama (6 madde × seviyeler)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--levels", default="", help="virgülle ayrılmış seviye listesi (boş=modun varsayılanı)")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--ceiling", type=float, default=0, help="süre tavanı (s); 0=otoruh (API 600/yerel 1200)")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--profile", default="bench")
    ap.add_argument("--hermes-bin", default="hermes")
    args = ap.parse_args()

    if args.selftest:
        selftest()
        return

    if not args.gate and not args.scan:
        print("HATA: --gate veya --scan ver")
        sys.exit(1)

    data = load_items()
    items = {it["id"]: it for it in data["items"]}
    models, _ = bench.load_models()
    by_id = {m["id"]: m for m in models}
    selected = [x.strip() for x in args.models.split(",") if x.strip()]
    unknown = [x for x in selected if x not in by_id]
    if unknown:
        print(f"HATA: kayıtlı olmayan model(ler): {unknown}")
        sys.exit(1)

    run_id = args.run_id or time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(RESULTS, f"d_{run_id}")
    os.makedirs(os.path.join(run_dir, "prompts"), exist_ok=True)
    cells_path = os.path.join(run_dir, "cells.jsonl")

    levels = ([x.strip() for x in args.levels.split(",") if x.strip()]
              or (data["gate_levels"] if args.gate else data["scan_levels"]))

    with open(cells_path, "a", encoding="utf-8") as cf:
        for mid in selected:
            model = by_id[mid]
            ceiling = args.ceiling or (API_CEILING if model.get("provider") == "deepseek"
                                       else LOCAL_CEILING)
            tok_ok = _tokenize_probe(model.get("base_url"))
            print(f"== {mid} | tavan {ceiling}s | hacim yöntemi: "
                  f"{'token' if tok_ok else 'char'} ==")
            use_items = ([items[i] for i in ("A1", "A2", "A3", "A4")] if args.gate
                         else [items[it["id"]] for it in data["items"]])
            for item in use_items:
                for level in levels:
                    for r in range(1, args.repeats + 1):
                        cell = run_cell(model, item, level, run_dir, args.profile,
                                         args.hermes_bin, ceiling, r, tokenize_ok=tok_ok)
                        cf.write(json.dumps(cell, ensure_ascii=False) + "\n")
                        cf.flush()
                        print(f"  {item['id']}×{level} r{r}: doğruluk={cell['dogruluk']} "
                              f"hacim={cell['reasoning_hacim']}({cell['olcum_yontemi']}) "
                              f"finish={cell['finish']} {cell['sure_sec']}s"
                              + (" [BÜTÇE]" if cell["butce_yetersiz"] else ""))

    if args.gate:
        cells = [json.loads(l) for l in open(cells_path, encoding="utf-8")]
        gates = {}
        for mid in selected:
            vols, fins = {}, {}
            for c in cells:
                if c["model"] != mid:
                    continue
                vols.setdefault(c["seviye"], []).append(c["reasoning_hacim"])
                fins.setdefault(c["seviye"], []).append(c["finish"])
            gates[mid] = gate_degerlendir(mid, vols, fins)
            gates[mid]["olcum_yontemi"] = ("token" if any(
                c["olcum_yontemi"] == "token" for c in cells if c["model"] == mid) else "char")
        with open(os.path.join(run_dir, "gate.json"), "w", encoding="utf-8") as f:
            json.dump(gates, f, ensure_ascii=False, indent=2)
        for mid, g in gates.items():
            print(f"D0 {mid}: oran={g['oran']} geçti={g['geçti']} — {g['not']}")

    print(f"\nkayıtlar: {cells_path}")


if __name__ == "__main__":
    main()