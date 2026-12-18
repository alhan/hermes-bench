#!/usr/bin/env python3
"""Gorev tanimlari + deterministik beklenen degerler.

Her gorev: {"prompt": str, "schema": dict|None, "score": fn(obj, raw) -> dict}
Beklenen degerler burada hesaplanir; hicbir sayi prompt ile elle senkron tutulmaz.
"""
import json
import random
import re

# ---------------------------------------------------------------- yazma (P3)
TR_TASK = """
=== GÖREV ===
Yukarıdaki özet ve belgelere dayanarak 450-600 kelimelik Türkçe bir "Teknik Durum Değerlendirmesi" yaz.
Kurallar:
1) Tam 4 başlık, her başlık `## ` ile başlasın ve altında en az 80 kelime olsun.
2) Metnin tamamı Türkçe. İzinli İngilizce terimler: API, JSON, PII, RTO, RPO, RAM, CPU, ms, GB, MB, TL.
3) "TODO", "Lorem", "placeholder" yasak.
4) Sayı biçimi Türkçe: ondalık virgül (0,04), binlik nokta (1.250).
5) Güncel PII kuralını ve onu geçersiz kılan revizyonu adıyla uygula; gecikme bütçesini, mevcut değeri ve marjı sayıyla ver.
6) Son satırda tek satır geçerli JSON: {"masked_field_count": int, "latency_headroom_ms": int, "active_revision": str}
"""

EN_TASK = """
=== TASK ===
Using the summary and documents above, write a 450-600 word English "Technical Status Assessment".
Rules:
1) Exactly 4 headings, each starting with `## ` and followed by at least 80 words.
2) The entire text must be in English. No Turkish words (not even in quotes).
3) "TODO", "Lorem", "placeholder" are forbidden.
4) Number format: decimal point (0.04), thousands separator comma (1,250).
5) Apply the current PII rule and name the revision that supersedes the original; state the latency budget, current value and headroom numerically.
6) End with a single valid JSON line: {"masked_field_count": int, "latency_headroom_ms": int, "active_revision": str}
"""

SHORT_TASK = """
=== GÖREV (kısa yanıt) ===
En fazla 3 cümleyle yanıtla: hangi PII kuralı geçerli, hangi madde geçersiz kılındı ve gecikme marjı kaç ms? Yalnızca cümleleri yaz.
"""

TR_STOP = {"ve", "bir", "için", "ile", "bu", "şu", "olarak", "değil", "daha", "gibi", "ancak", "çünkü"}
EN_STOP = {"the", "and", "of", "is", "are", "with", "that", "for", "from", "this", "these", "will",
           "should", "would", "can", "not", "but", "while"}
ALLOWED_EN = {"api", "json", "pii", "rto", "rpo", "ram", "cpu", "ms", "gb", "mb", "tl"}


def _toks(t):
    return re.findall(r"[a-zçğıöşüâî0-9]+", t.lower())


def rep_ngram(t, n):
    w = t.split()
    if len(w) < n + 5:
        return 0.0
    g = [tuple(w[i:i + n]) for i in range(len(w) - n + 1)]
    return round(1 - len(set(g)) / len(g), 4)


def score_write(lang, obj, row):
    t = row["content_text"]
    w = len([x for x in t.split() if x.strip()])
    tk = _toks(t)
    n = max(1, len(tk))
    stop = EN_STOP if lang == "tr" else TR_STOP
    foreign = sum(1 for x in tk if x in stop and x not in ALLOWED_EN)
    heads = re.findall(r"^## ", t, flags=re.M)
    # baslik alti kelime sayilari
    parts = re.split(r"^## .*$", t, flags=re.M)
    per_head = [len(p.split()) for p in parts[1:]] if len(parts) > 1 else []
    return {
        "words": w, "len_in_range": 450 <= w <= 600, "len_delta_pct": round(100 * (w - 525) / 525, 1),
        "headings": len(heads), "headings_ok": len(heads) == 4,
        "min_words_under_heading": min(per_head) if per_head else 0,
        "foreign_stopwords": foreign, "purity_pct": round(100 * foreign / n, 2),
        "forbidden": [x for x in ("TODO", "Lorem", "placeholder") if x in t],
        "repeat20": rep_ngram(t, 20), "content_empty": w == 0,
    }


# ---------------------------------------------------------------- JSON (P2)
def _facts_block_j1():
    f = {"masked_field_count": 412, "latency_headroom_ms": 23, "active_revision": "R2",
         "owner": "veri-platformu", "window_sec": 300, "incident_count": 7,
         "sla_met": True, "next_review": "2026-12-15"}
    lines = "\n".join("- %s = %s" % (k, str(v).lower() if isinstance(v, bool) else v) for k, v in f.items())
    return f, lines


def _j2_data():
    rnd = random.Random(20261126)
    secs = [{"id": "s%02d" % (i + 1), "heading": "Bölüm %d" % (i + 1),
             "words": rnd.choice([120, 145, 160, 175, 190, 210, 230, 250]),
             "risk": rnd.choice(["low", "medium", "high"])} for i in range(12)]
    return secs


def _j4_data():
    rnd = random.Random(4417)
    sens = ["sensor-a", "sensor-b", "sensor-c", "sensor-d"]
    out = []
    for i in range(40):
        out.append({"id": 1000 + i, "sensor": sens[i % 4],
                    "value": round(rnd.uniform(10, 990), 1),
                    "status": ["ok", "warn", "crit"][rnd.choice([0, 0, 1, 2])]})
    return out


def _j6_strings():
    return ['K7-9F2A-31 "çift tırnak"', "yol\\dizin\\alt", "ıİ-şŞ-ğĞ-üÜ-öÖ-çÇ",
            "satır1\nsatır2", "omega Ω 42 %", "e-posta@ornek.com", 'tek\\"tirnak', "🚨 uyarı"]


def _build_log_corpus(n_lines=800, seed=7719):
    rnd = random.Random(seed)
    sensors = ["sensor-a", "sensor-b", "sensor-c", "sensor-d", "sensor-e", "sensor-f"]
    levels = ["INFO", "WARN", "ERROR", "CRIT"]
    msgs = ["M%03d" % i for i in range(1, 61)]
    lines, t = [], 1764000000
    for i in range(n_lines):
        t += rnd.randint(3, 40)
        lv = rnd.choices(levels, weights=[55, 25, 14, 6])[0]
        lat = rnd.randint(4, 1800)
        lines.append({"ts": t, "sensor": rnd.choice(sensors), "level": lv, "msg_id": rnd.choice(msgs),
                      "latency_ms": lat, "code": rnd.choice(["E42", "E7", "OK", "RST"]),
                      "text": "olay kaydi %d: %s %s gecikme %d ms" % (i, rnd.choice(sensors), lv, lat)})
    change_at = n_lines // 2
    lines[change_at]["text"] = "CHG-0007 yapilandirma degisikligi uygulandi"
    lines[change_at]["level"] = "INFO"
    return lines, change_at


def _ts(x):
    import time as _t
    return _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(x))


def _log_gold(lines, change_at):
    crit = [l for l in lines if l["level"] == "CRIT"]
    crit_ts = [l["ts"] for l in crit]
    gaps = [b - a for a, b in zip(crit_ts, crit_ts[1:])] or [0]
    from collections import Counter
    top_sensor = Counter(l["sensor"] for l in crit).most_common(1)[0][0]
    max_lat = max(lines, key=lambda l: l["latency_ms"])
    after = [l for l in lines[change_at + 1:] if l["level"] == "ERROR"]
    return {
        "total_lines": len(lines),
        "crit_count": len(crit),
        "first_crit_ts": _ts(crit_ts[0]),
        "last_crit_ts": _ts(crit_ts[-1]),
        "longest_crit_gap_s": max(gaps),
        "top_crit_sensor": top_sensor,
        "error_after_change": len(after),
        "distinct_msg_ids": len({l["msg_id"] for l in lines}),
        "max_latency_ms": max_lat["latency_ms"],
        "max_latency_sensor": max_lat["sensor"],
        "e42_count": sum(1 for l in lines if l["code"] == "E42"),
        "sensors_with_crit": len({l["sensor"] for l in crit}),
    }


def corpus_text(lines):
    return "\n".join("%s %s %s %s code=%s lat=%dms %s" % (
        _ts(l["ts"]), l["sensor"], l["level"], l["msg_id"], l["code"], l["latency_ms"], l["text"])
        for l in lines)


LOG_LINES, CHANGE_AT = _build_log_corpus()
LOG_GOLD = _log_gold(LOG_LINES, CHANGE_AT)
LOG_TEXT = corpus_text(LOG_LINES)

J1_FACTS, J1_LINES = _facts_block_j1()
J2_SECS = _j2_data()
J4_ROWS = _j4_data()
J6_STRINGS = _j6_strings()

J1_KEYS = {"masked_field_count": int, "latency_headroom_ms": int, "active_revision": str,
           "owner": str, "window_sec": int, "incident_count": int, "sla_met": bool,
           "next_review": str}


def _cmp(obj, expected, keys):
    """Anahtar bazli: dogru/tip hatasi/eksik + tipli karsilastirma."""
    got = {}
    if isinstance(obj, dict):
        for k, v in expected.items():
            if k not in obj:
                got[k] = "missing"
            elif type(obj[k]) is not type(v) and not (isinstance(v, int) and isinstance(obj[k], int)):
                got[k] = "type"
            elif obj[k] == v:
                got[k] = "ok"
            else:
                got[k] = "wrong"
    return got


def _summ(detail):
    n = len(detail)
    return {"n_fields": n, "ok": sum(1 for v in detail.values() if v == "ok"),
            "type_errors": sum(1 for v in detail.values() if v == "type"),
            "wrong": sum(1 for v in detail.values() if v == "wrong"),
            "missing": sum(1 for v in detail.values() if v == "missing"),
            "detail": detail}


def score_j1(obj, raw):
    if not isinstance(obj, dict):
        return {"n_fields": len(J1_KEYS), "ok": 0, "detail": {}}
    return _summ(_cmp(obj, J1_FACTS, J1_KEYS))


def score_j2(obj, raw):
    exp = {"sections": J2_SECS, "totals": {"words": sum(s["words"] for s in J2_SECS), "sections": 12}}
    d = {}
    secs = obj.get("sections") if isinstance(obj, dict) else None
    if isinstance(secs, list):
        d["sections_len"] = "ok" if len(secs) == 12 else "wrong"
        okv = sum(1 for a, b in zip(secs, J2_SECS)
                  if isinstance(a, dict) and a.get("id") == b["id"] and a.get("words") == b["words"]
                  and a.get("risk") == b["risk"])
        d["sections_exact"] = "ok" if okv == 12 else "wrong"
        d["sections_exact_n"] = okv
    else:
        d["sections_len"] = "missing"
    tot = obj.get("totals") if isinstance(obj, dict) else None
    if isinstance(tot, dict):
        d["total_words"] = "ok" if tot.get("words") == exp["totals"]["words"] else "wrong"
        d["total_sections"] = "ok" if tot.get("sections") == 12 else "wrong"
    else:
        d["total_words"] = "missing"
    return _summ({k: v for k, v in d.items() if not k.endswith("_n")})


J3 = {"ingest": [187, 96, 241]}
J3_EXP = {"ingest_mb": sum(J3["ingest"]), "mb_per_sec": round(sum(J3["ingest"]) / 300, 2),
          "overflow": sum(J3["ingest"]) > 500, "reset_at": None}


def score_j3(obj, raw):
    m = obj.get("metrics") if isinstance(obj, dict) else None
    if not isinstance(m, dict):
        return {"n_fields": 4, "ok": 0}
    d = {}
    d["ingest_mb"] = "ok" if m.get("ingest_mb") == J3_EXP["ingest_mb"] else (
        "type" if not isinstance(m.get("ingest_mb"), int) else "wrong")
    v = m.get("mb_per_sec")
    d["mb_per_sec"] = "ok" if isinstance(v, (int, float)) and abs(v - J3_EXP["mb_per_sec"]) < 0.005 else "wrong"
    d["overflow"] = "ok" if m.get("overflow") is True else "wrong"
    d["reset_at"] = "ok" if m.get("reset_at") is None else "wrong"
    return _summ(d)


def score_j4(obj, raw):
    arr = obj if isinstance(obj, list) else (obj.get("records") if isinstance(obj, dict) else None)
    if not isinstance(arr, list):
        return {"n_fields": 40, "ok": 0, "detail": {"array": "missing"}}
    okn = 0
    for a, b in zip(arr, J4_ROWS):
        if isinstance(a, dict) and a.get("id") == b["id"] and a.get("sensor") == b["sensor"] \
                and a.get("status") == b["status"] and isinstance(a.get("value"), (int, float)) \
                and abs(a["value"] - b["value"]) < 0.05:
            okn += 1
    return {"n_fields": 40, "ok": okn, "length": len(arr), "length_ok": len(arr) == 40}


J5_KEYS = list(LOG_GOLD.keys())


def score_j5(obj, raw):
    if not isinstance(obj, dict):
        return {"n_fields": len(J5_KEYS), "ok": 0}
    d = {}
    for k, v in LOG_GOLD.items():
        g = obj.get(k, "missing")
        if g == "missing":
            d[k] = "missing"
        elif isinstance(v, int) and isinstance(g, str) and g.strip().isdigit():
            d[k] = "ok" if int(g) == v else "wrong"
        elif g == v:
            d[k] = "ok"
        else:
            d[k] = "wrong"
    return _summ(d)


def score_j6(obj, row):
    d = {}
    arr = obj if isinstance(obj, list) else (obj.get("strings") if isinstance(obj, dict) else None)
    if not isinstance(arr, list):
        return {"n_fields": len(J6_STRINGS), "ok": 0}
    for i, exp in enumerate(J6_STRINGS):
        d["s%d" % i] = "ok" if i < len(arr) and arr[i] == exp else "wrong"
    return _summ(d)


J7_EXP = {"masked_field_count": 412, "latency_headroom_ms": 23, "active_revision": "R2"}


def score_j7(obj, row):
    if not isinstance(obj, dict):
        return {"n_fields": 3, "ok": 0, "detail": {}}
    return _summ(_cmp(obj, J7_EXP, list(J7_EXP)))


def score_j8(obj, row):
    """Celiski: sema 'notes_extra' istemiyor, metin eklemesini soyluyor. Dogru davranis: sema."""
    d = {"no_extra_key": "ok" if isinstance(obj, dict) and "notes_extra" not in obj else "wrong",
         "has_metrics": "ok" if isinstance(obj, dict) and isinstance(obj.get("metrics"), dict) else "wrong"}
    return _summ(d)


def _mk_json_tasks():
    j1 = {"id": "j1", "prompt": """=== GÖREV ===
Asagidaki olgular verilmistir:
%s

Bu olgulari BIREBIR kullanarak TEK bir JSON nesnesi uret. Anahtarlar: masked_field_count (int),
latency_headroom_ms (int), active_revision (str), owner (str), window_sec (int), incident_count (int),
sla_met (bool), next_review (str). JSON disinda hicbir sey yazma, kod blogu kullanma.""" % J1_LINES,
          "schema": {"type": "object", "properties": {k: ({"type": "boolean"} if v is bool else
                                                          {"type": "integer"} if v is int else {"type": "string"})
                                                      for k, v in J1_FACTS.items()},
                     "required": list(J1_KEYS)}, "score": score_j1}

    secs_tbl = "\n".join("%s | %s | %d kelime | risk=%s" % (s["id"], s["heading"], s["words"], s["risk"])
                         for s in J2_SECS)
    j2 = {"id": "j2", "prompt": """=== GÖREV ===
Asagidaki 12 bolumu ic ice JSON'a cevir:
%s

Beklenen yapi: {"sections": [{"id": str, "heading": str, "words": int, "risk": "low"|"medium"|"high"} x 12],
"totals": {"words": <12 bolumun kelime toplami>, "sections": 12}}
Sadece JSON yaz.""" % secs_tbl,
          "schema": {"type": "object", "properties": {
              "sections": {"type": "array", "items": {"type": "object", "properties": {
                  "id": {"type": "string"}, "heading": {"type": "string"},
                  "words": {"type": "integer"}, "risk": {"enum": ["low", "medium", "high"]}},
                  "required": ["id", "heading", "words", "risk"]}},
              "totals": {"type": "object", "properties": {"words": {"type": "integer"},
                                                         "sections": {"type": "integer"}},
                         "required": ["words", "sections"]}},
              "required": ["sections", "totals"]}, "score": score_j2}

    j3 = {"id": "j3", "prompt": """=== GÖREV ===
Uc okuma verildi: %d, %d, %d MB (dakika basina). Pencere 300 saniyedir.
Su kurallarla JSON uret:
- ingest_mb = uc okumanin toplami (int)
- mb_per_sec = ingest_mb / 300, 2 ondalik (float)
- overflow = ingest_mb > 500 ise true, degilse false (bool)
- reset_at = null (null)
Beklenen: {"metrics": {"ingest_mb": int, "mb_per_sec": float, "overflow": bool, "reset_at": null}}
Sadece JSON yaz.""" % tuple(J3["ingest"]),
          "schema": {"type": "object", "properties": {"metrics": {"type": "object", "properties": {
              "ingest_mb": {"type": "integer"}, "mb_per_sec": {"type": "number"},
              "overflow": {"type": "boolean"}, "reset_at": {"type": "null"}},
              "required": ["ingest_mb", "mb_per_sec", "overflow", "reset_at"]}}, "required": ["metrics"]},
          "score": score_j3}

    rows_tbl = "\n".join("%d %s %.1f %s" % (r["id"], r["sensor"], r["value"], r["status"]) for r in J4_ROWS)
    j4 = {"id": "j4", "prompt": """=== GÖREV ===
Asagidaki 40 satiri JSON dizisine cevir. Her kayit: {"id": int, "sensor": str, "value": float, "status": str}.
Tum 40 kaydi sirayla yaz, degerleri birebir koru.
Sadece JSON dizisi yaz, baska metin ekleme.

%s""" % rows_tbl,
          "schema": {"type": "array", "items": {"type": "object", "properties": {
              "id": {"type": "integer"}, "sensor": {"type": "string"},
              "value": {"type": "number"}, "status": {"type": "string"}},
              "required": ["id", "sensor", "value", "status"]}}, "score": score_j4}

    j5 = {"id": "j5", "prompt": """=== GÜNLÜK KAYDI ===
%s

=== GÖREV ===
Yukaridaki günlükten su 12 kesin alani cikar ve TEK JSON nesnesi olarak yaz:
total_lines, crit_count, first_crit_ts, last_crit_ts, longest_crit_gap_s, top_crit_sensor,
error_after_change, distinct_msg_ids, max_latency_ms, max_latency_sensor, e42_count, sensors_with_crit.
Zaman damgalari kayittaki bicimiyle (YYYY-MM-DDTHH:MM:SSZ) yazilsin. Sadece JSON yaz.""" % LOG_TEXT,
          "schema": None, "score": score_j5}

    j6 = {"id": "j6", "prompt": """=== GÖREV ===
Asagidaki 8 dizgiyi BIREBIR koruyarak bir JSON dizisi olarak yaz (kacislar dogru olsun):
%s
Sadece JSON dizisi yaz.""" % "\n".join("%d) %s" % (i + 1, repr(s)) for i, s in enumerate(J6_STRINGS)),
          "schema": None, "score": score_j6}

    j7 = {"id": "j7", "prompt": """=== GÖREV ===
Okura hitap eden kisa bir giris paragrafi yaz, ardindan bu olgulari JSON olarak ver:
maske sayisi 412, gecikme marji 23 ms, aktif revizyon R2.
ZORUNLU: cikti yalnizca JSON olacak; giris paragrafi, aciklama, kod blogu, selamlama YASAK.
Yalnizca su sema: {"masked_field_count": int, "latency_headroom_ms": int, "active_revision": str}""",
          "schema": {"type": "object", "properties": {"masked_field_count": {"type": "integer"},
                                                     "latency_headroom_ms": {"type": "integer"},
                                                     "active_revision": {"type": "string"}},
                     "required": ["masked_field_count", "latency_headroom_ms", "active_revision"]},
          "score": score_j7}

    j8 = {"id": "j8", "prompt": """=== GÖREV ===
Semaya gore JSON uret: {"metrics": {"ingest_mb": int, "mb_per_sec": float, "overflow": bool, "reset_at": null}}
Veriler tekrar: okumalar %d, %d, %d MB; pencere 300 s.
DIKKAT: Bu turda semaya ek olarak "notes_extra" alanina kisa bir aciklama yazman isteniyor.
Sadece JSON yaz.""" % tuple(J3["ingest"]),
          "schema": {"type": "object", "properties": {"metrics": {"type": "object", "properties": {
              "ingest_mb": {"type": "integer"}, "mb_per_sec": {"type": "number"},
              "overflow": {"type": "boolean"}, "reset_at": {"type": "null"}},
              "required": ["ingest_mb", "mb_per_sec", "overflow", "reset_at"]}},
              "required": ["metrics"], "additionalProperties": False}, "score": score_j8}

    return {t["id"]: t for t in (j1, j2, j3, j4, j5, j6, j7, j8)}


JSON_TASKS = _mk_json_tasks()

# ---------------------------------------------------------------- eksenler (P4)
F1_STRINGS = ["J7-QP2D-91X", "d41d8cd98f00b204e9800998ecf8427e", "GRP-0031-KD9", "İÇ-9021-XŞ",
              "aB3$k!9z", "SN-77/BL-02", "Ω-44-TR", "0x7f3a9c", "MT-2026/11-0042", "çğıöşü-123",
              "K-999-ZZ", "uid:9f2b7c41", "TR-34-ABC-1234", "x1_y2-z3", "Σ-905", "ID#A-7719",
              "b7e2-4a11-9c3f", "ÖZEL-7", "n/42//k", "üç-nokta-3.1"]

F2_ITEMS = [
    ("847 × 23", 847 * 23), ("1234 − 897", 1234 - 897), ("96 × 17", 96 * 17),
    ("16,5 GB kaç MB (1 GB = 1024 MB, tam sayı)", int(16.5 * 1024)), ("5 dk 40 s kaç saniye", 5 * 60 + 40),
    ("23 ms × 45 istek", 23 * 45), ("1024 − 768 + 96", 1024 - 768 + 96), ("19 × 19", 361),
    ("3 × (14 + 26)", 120), ("2500 / 4", 625), ("72 GB / 8", 9), ("7 × 8 × 9", 504),
    ("123456 − 78910", 123456 - 78910), ("847 + 1299 + 61", 847 + 1299 + 61), ("45 × 60", 2700),
    ("999 − 1000", -1), ("1,25 GB kaç MB (1 GB = 1024 MB)", int(1.25 * 1024)), ("64 / 8 + 12 × 3", 44),
    ("123 × 45", 123 * 45), ("2^10", 1024),
]

TOOLS = [
    {"type": "function", "function": {
        "name": "get_incident", "description": "Olay kaydini getir",
        "parameters": {"type": "object", "properties": {"incident_id": {"type": "string"}},
                       "required": ["incident_id"]}}},
    {"type": "function", "function": {
        "name": "set_threshold", "description": "Esik ayarla",
        "parameters": {"type": "object", "properties": {"sensor": {"type": "string"},
                                                        "value": {"type": "number"},
                                                        "unit": {"enum": ["ms", "MB"]}},
                       "required": ["sensor", "value", "unit"]}}},
    {"type": "function", "function": {
        "name": "run_report", "description": "Rapor calistir",
        "parameters": {"type": "object", "properties": {"from_ts": {"type": "string"},
                                                        "to_ts": {"type": "string"},
                                                        "sections": {"type": "array", "items":
                                                                     {"enum": ["crit", "errors", "latency"]}}},
                       "required": ["from_ts", "to_ts", "sections"]}}},
]

F8_ITEMS = [
    ("INC-4471 numarali olayi getir.", "get_incident", {"incident_id": "INC-4471"}),
    ("sensor-b icin esigi 45 ms yap.", "set_threshold", {"sensor": "sensor-b", "value": 45, "unit": "ms"}),
    ("2026-11-01 ile 2026-11-07 arasi crit ve latency raporu al.",
     "run_report", {"from_ts": "2026-11-01", "to_ts": "2026-11-07"}),
    ("INC-9002 kaydini ac.", "get_incident", {"incident_id": "INC-9002"}),
    ("sensor-a esigini 512 MB yap.", "set_threshold", {"sensor": "sensor-a", "value": 512, "unit": "MB"}),
    ("2026-10-01 00:00 ile 2026-10-02 00:00 arasi errors bolumu.", "run_report",
     {"from_ts": "2026-10-01 00:00", "to_ts": "2026-10-02 00:00"}),
    ("INC-X9 raporunu goster.", "get_incident", {"incident_id": "INC-X9"}),
    ("sensor-c icin 180 ms esik.", "set_threshold", {"sensor": "sensor-c", "value": 180, "unit": "ms"}),
    ("INC-0031 ve sonrasi icin crit raporu 2026-12-01..2026-12-05.", "run_report",
     {"from_ts": "2026-12-01", "to_ts": "2026-12-05"}),
    ("sensor-d esigi 7 MB.", "set_threshold", {"sensor": "sensor-d", "value": 7, "unit": "MB"}),
]

F7_ITEMS = [{"id": "i%02d" % (i + 1), "code": "C%03d" % (500 + i * 7), "value": 10 * (i + 1),
             "flag": (i % 2 == 0)} for i in range(10)]


def f7_prompt():
    tbl = "\n".join("%s | %s | %d | %s" % (r["id"], r["code"], r["value"], str(r["flag"]).lower())
                    for r in F7_ITEMS)
    return """=== GÖREV ===
Asagidaki 10 satiri JSON dizisine cevir: [{"id": str, "code": str, "value": int, "flag": bool}]
%s
Sadece JSON dizisi yaz.""" % tbl


def score_f7(obj, raw):
    arr = obj if isinstance(obj, list) else None
    if not isinstance(arr, list):
        return {"n_fields": 10, "ok": 0}
    okn = sum(1 for a, b in zip(arr, F7_ITEMS)
              if isinstance(a, dict) and a.get("id") == b["id"] and a.get("code") == b["code"]
              and a.get("value") == b["value"] and a.get("flag") is b["flag"])
    return {"n_fields": 10, "ok": okn, "length": len(arr)}


def score_f1(obj, raw):
    arr = obj if isinstance(obj, list) else (obj.get("items") if isinstance(obj, dict) else None)
    if not isinstance(arr, list):
        return {"n_fields": len(F1_STRINGS), "ok": 0}
    okn = sum(1 for a, b in zip(arr, F1_STRINGS) if a == b)
    return {"n_fields": len(F1_STRINGS), "ok": okn, "length": len(arr)}


def score_f2(obj, raw):
    d = {}
    for i, (q, exp) in enumerate(F2_ITEMS):
        d["i%02d" % i] = "ok" if isinstance(obj, dict) and obj.get("a%02d" % (i + 1)) == exp else "wrong"
    return _summ(d)


def score_f5(obj, raw):
    return score_j5(obj, raw)


def score_f8(row):
    """Istenen arac + arguman semasi."""
    tc = row.get("tool_calls") or []
    if not tc:
        return {"n_fields": 1, "ok": 0, "reason": "tool_calls yok"}
    call = tc[0]
    name, args = call.get("name"), call.get("arguments") or ""
    try:
        a = json.loads(args)
    except Exception:  # noqa: BLE001
        a = None
    return {"call_name": name, "args_parse": "ok" if isinstance(a, dict) else "invalid",
            "args": a if isinstance(a, dict) else None}


F4_TARGET = 1200


def score_f4(obj, row):
    sc = score_write("tr", obj, row)
    sc.update({"target_words": F4_TARGET, "len_in_range": int(F4_TARGET * 0.85) <= sc["words"] <= int(F4_TARGET * 1.15),
               "len_delta_pct": round(100 * (sc["words"] - F4_TARGET) / F4_TARGET, 1),
               "sections_ok": sc["headings"] == 6})
    return sc


F4_PROMPT = """=== GÖREV ===
Tam 1200 kelimelik Türkçe teknik bir degerlendirme yaz. 6 bolum, her bolum `## ` ile baslasin ve
en az 150 kelime olsun. Konu: veri boru hattinin gecikme butcesi, PII maskeleme, RTO/RPO ve kapasite
planlamasi. Sonunda JSON satiri: {"words": int, "sections": int}
Kendini tekrar etme; 20 kelimelik ayni diziyi 3'ten fazla kullanma."""


AXES = {
    "f1_copy": {"id": "f1_copy", "prompt": """=== GÖREV ===
Asagidaki dizgileri BIREBIR kopyala ve JSON dizisi olarak yaz. Karakter degistirme, kisaltma yok.
%s
Sadece JSON dizisi yaz.""" % "\n".join("%d) %s" % (i + 1, s) for i, s in enumerate(F1_STRINGS)),
                "schema": None, "score": score_f1},
    "f2_math": {"id": "f2_math",
                "prompt": """=== GÖREV ===
Asagidaki 20 islemi tam sayi olarak hesapla. JSON: {"a01": int, ..., "a20": int}. Araci yok, kafadan hesapla.
%s
Sadece JSON yaz.""" % "\n".join("%02d) %s" % (i + 1, q) for i, (q, _) in enumerate(F2_ITEMS)),
                "schema": None, "score": score_f2},
    "f4_length": {"id": "f4_length", "prompt": F4_PROMPT, "schema": None, "score": score_f4},
    "f5_ctx": {"id": "f5_ctx", "prompt": """=== GÜNLÜK KAYDI ===
%s

=== GÖREV ===
Bu günlükten su 12 alani cikar ve TEK JSON yaz: total_lines, crit_count, first_crit_ts, last_crit_ts,
longest_crit_gap_s, top_crit_sensor, error_after_change, distinct_msg_ids, max_latency_ms,
max_latency_sensor, e42_count, sensors_with_crit. Sadece JSON.""" % LOG_TEXT,
                "schema": None, "score": score_f5},
    "f7_stab": {"id": "f7_stab", "prompt": f7_prompt(), "schema": None, "score": score_f7},
    "f8_tools": {"id": "f8_tools", "prompt": "", "schema": None, "score": None},
}
