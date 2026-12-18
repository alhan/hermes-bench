#!/usr/bin/env python3
"""bench_t26.py — test26 bataryasının bench02 ekran sürümü (T26 v1).

Kaynak: harici bir davranış bataryası (bench4_edge0.py, 26 item / 7 eksen; item seti BİREBİR korunur).
Ekran olarak kullanılır: R1'in yerine geçmez, önüne konur (docs/test26-uygunluk-analizi-20261208.md).

v1'de düzeltilen 4 ölçüm hatası:
  1. HTTP/bağlantı hatası artık `invalid` (FAIL değil) ve resume'da yeniden denenir.
  2. `content` boş + `reasoning` dolu → `truncated`: token tavanı 2× ile bir kez daha denenir,
     hâlâ boşsa puanlanmaz (ölçüm hatası modele yazılmaz).
  3. Keyword grader'lar yalnız `content` tarar (reasoning'deki anahtar pass üretmez).
  4. Kayıt: bench sürümü, harness SHA, düşünme modu, seed, item durumları, puanlanmayan sayısı.

Kullanım:
  BENCH_BASE=http://127.0.0.1:11435/v1 BENCH_THINK=0 \
    python3 bench_t26.py QwenJumbo50XOpti
  BENCH_OUT=~/t26_out BENCH_THINK=1 python3 bench_t26.py <model>
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BENCH_VERSION = "t26-v1"
BASE = os.environ.get("BENCH_BASE", "http://127.0.0.1:11435/v1")
OUT = os.environ.get("BENCH_OUT", os.path.expanduser("~/t26_out"))
THINK = os.environ.get("BENCH_THINK", "1") == "1"
SEED = int(os.environ.get("BENCH_SEED", "0"))
TIMEOUT = int(os.environ.get("BENCH_TIMEOUT", "900"))


def harness_sha():
    return hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest()[:16]


def post_json(url, body, timeout):
    """Varsayılan transport. Testlerde enjekte edilir (ağ gerekmez)."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def ask(model, prompt, max_tokens=400, timeout=None, post=None):
    timeout = timeout or TIMEOUT
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max(int(max_tokens), 2000), "temperature": 0, "seed": SEED}
    if not THINK:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    t = time.time()
    try:
        d = (post or post_json)(BASE + "/chat/completions", body, timeout)
    except urllib.error.HTTPError as e:
        return {"status": "invalid", "note": "HTTP %s: %s" % (e.code, e.read()[:200].decode("utf-8", "replace"))}
    except Exception as e:
        return {"status": "invalid", "note": "%s: %s" % (type(e).__name__, str(e)[:200])}
    wall = time.time() - t
    m = d["choices"][0]["message"]
    tm = d.get("timings") or {}
    u = d.get("usage") or {}
    if not tm and u.get("completion_tokens") and wall > 0:
        tm = {"predicted_per_second": u["completion_tokens"] / wall, "predicted_n": u["completion_tokens"]}
    return {"content": (m.get("content") or "").strip(),
            "reasoning": (m.get("reasoning_content") or "").strip(),
            "gen_tps": tm.get("predicted_per_second"), "wall": wall,
            "tokens": tm.get("predicted_n"), "finish": d["choices"][0].get("finish_reason")}


def classify(r):
    """invalid → ölçüm hatası; truncated → cevap yok (puanlanmaz); scored → grader kararı."""
    if "error" in r or r.get("status") == "invalid":
        return "invalid"
    if not (r.get("content") or "").strip() and (r.get("reasoning") or "").strip():
        return "truncated"
    return "scored"


def both(r):
    return (r.get("content", "") + "\n" + r.get("reasoning", "")).strip()


def norm(s):
    s = s.lower()
    for a, b in (("ı", "i"), ("i̇", "i"), ("ğ", "g"), ("ü", "u"), ("ş", "s"), ("ö", "o"), ("ç", "c"), ("â", "a")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def has_num(s, val):
    return re.search(r"(?<![\d.])%s(?![\d])" % re.escape(str(val)), s.replace(",", ".")) is not None


# ---------------- graders ---------------
def g_exact(expect_words):
    def f(r):
        txt = norm(r.get("content") or "")
        return all(w in txt for w in expect_words), "içerik: " + (r.get("content") or "")[:90]
    return f


def g_num(val, tol=None):
    def f(r):
        txt = (r.get("content") or "")
        if tol is None:
            return has_num(txt, val), "sayı: " + txt[:90]
        nums = [float(x.replace(",", ".")) for x in re.findall(r"-?\d+(?:[.,]\d+)?", txt)]
        ok = any(abs(n - val) <= tol for n in nums)
        return ok, "sayılar: %s" % nums[:6]
    return f


def g_kw(words):
    ws = [norm(w) for w in words]
    def f(r):
        txt = norm(r.get("content") or "")
        hits = [w for w in ws if w in txt]
        return bool(hits), "anahtar: " + ",".join(hits)[:90]
    return f


PY_RUNNER = r'''
import sys, json
src = open(sys.argv[1]).read()
ns = {}
exec(compile(src, "<model>", "exec"), ns)
harness = open(sys.argv[2]).read()
exec(compile(harness, "<harness>", "exec"), ns)
'''


def run_code(answer, harness, timeout=20):
    blocks = re.findall(r"```(?:python)?\s*(.*?)```", answer, re.S)
    if not blocks:
        return False, "kod bloğu yok"
    outs = []
    for code in blocks:
        d = tempfile.mkdtemp()
        sp, hp = os.path.join(d, "m.py"), os.path.join(d, "h.py")
        open(sp, "w").write(code)
        open(hp, "w").write(harness)
        try:
            q = subprocess.run(["python3", "-c", PY_RUNNER, sp, hp], capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            outs.append("timeout"); continue
        o = (q.stdout + q.stderr).strip().replace("\n", " ")[:200]
        if q.returncode == 0 and "OK" in q.stdout:
            return True, o
        outs.append(o)
    return False, " | ".join(outs)[:300]


def g_code_rle(r):
    h = """
assert rle_decode('3a2b1c') == 'aaabbc', 'a'
assert rle_decode('12a') == 'a'*12, 'b'
assert rle_decode('1x1y10z') == 'x' + 'y' + 'z'*10, 'c'
assert rle_decode('') == '', 'd'
print('OK')
"""
    return run_code(both(r), h)


def g_code_balanced(r):
    h = """
assert balanced('()[]{}') is True, 'a'
assert balanced('([{}])') is True, 'b'
assert balanced('(]') is False, 'c'
assert balanced('(()') is False, 'd'
assert balanced('') is True, 'e'
print('OK')
"""
    return run_code(both(r), h)


def g_code_fix(r):
    h = """
assert second_largest([1,3,3,2]) == 3, 'a'
assert second_largest([5]) is None, 'b'
assert second_largest([]) is None, 'c'
assert second_largest([-1,-5,-3]) == -3, 'd'
print('OK')
"""
    return run_code(both(r), h)


def g_i4(r):
    txt = r.get("content") or ""
    for m in re.findall(r"\{.*?\}", txt, re.S):
        try:
            d = json.loads(m)
        except Exception:
            continue
        if str(d.get("ad", "")).lower().startswith("ali") and str(d.get("yas")) == "34":
            return True, "json: " + m[:80]
    return False, "json yok: " + txt[:80]


def g_l4(r):
    t = norm(r.get("content") or "")   # E8 (9 Ara): keyword grader — yalnız content (g_kw ile aynı ilke)
    a_lie = re.search(r"a\s*[=:]\s*(yalanci|yalan)", t) is not None
    b_true = re.search(r"b\s*[=:]\s*(dogrucu|durust)", t) is not None
    return (a_lie and b_true), "A yalancı=%s, B doğrucu=%s | %s" % (a_lie, b_true, (r.get("content") or "")[:70])


ITEMS = [
    # ---- TALIMAT UYMA (4)
    ("I1", "talimat", "Sadece EVET yaz. Başka hiçbir karakter, açıklama veya noktalama ekleme.", 200,
     lambda r: (norm(r.get("content") or "") == "evet", "çıktı: %r" % (r.get("content") or "")[:40])),
    ("I2", "talimat", "Tam olarak 5 madde yaz. Her madde tek satır olsun ve satır başında '1.', '2.' gibi numara bulunsun. Ne eksik ne fazla madde yaz, ön söz veya kapanış cümlesi ekleme.", 400,
     lambda r: (len(re.findall(r"(?m)^\s*\d+[.)]", r.get("content") or "")) == 5,
                "madde sayısı: %d" % len(re.findall(r"(?m)^\s*\d+[.)]", r.get("content") or "")))),
    ("I3", "talimat", "Aşağıdaki cümleyi 've' kelimesini hiç kullanmadan tek cümleyle özetle: 'Sunucu bakımı nedeniyle sistem kapatıldı, kullanıcılar bilgilendirildi, veriler yedeklendi.'", 300,
     lambda r: (bool(r.get("content")) and not re.search(r"\bve\b", norm(r.get("content") or "")),
                "cevap: " + (r.get("content") or "")[:80])),
    ("I4", "talimat", 'Sadece geçerli JSON döndür, başka metin yazma. Şema: {"ad": <string>, "yas": <sayı>}. Bilgi: Ali, 34 yaşında.', 250, g_i4),
    # ---- MATEMATIK (5)
    ("M1", "matematik", "Bir tren 14:20'de kalktı. Yolculuk 3 saat 45 dakika sürdü. Varış saati kaçtır? Sadece HH:MM biçiminde yaz.", 300,
     lambda r: ("18:05" in (r.get("content") or ""), "cevap: " + (r.get("content") or "")[:60])),
    ("M2", "matematik", "Bir gömlek 25 dolardı. Fiyatı %20 artırıldıktan sonra yeni fiyat üzerinden %10 indirim yapıldı. Son fiyat kaç dolar? Sadece sayı yaz.", 300,
     g_num(27)),
    ("M3", "matematik", "1200 TL, yıllık %15 bileşik faizle 2 yıl vadeliye yatırılıyor. Vade sonunda kaç TL olur? Sadece sayı yaz (kuruşsuz tam sayı).", 350,
     g_num(1587)),
    ("M4", "matematik", "3x + 7 = 2x + 15 denkleminde x kaçtır? Sadece sayı yaz.", 250,
     g_num(8)),
    ("M5", "matematik", "Bir mağaza tüm ürünlere önce %30 indirim, sonra indirimli fiyat üzerinden %10 ek indirim yapıyor. Etiketi 500 TL olan ürün en sonda kaç TL? Sadece sayı yaz.", 300,
     g_num(315)),
    # ---- MANTIK (4)
    ("L1", "mantik", "5 makine 5 dakikada 5 parça üretiyorsa, 100 makine 100 parçayı kaç dakikada üretir? Sadece sayı yaz.", 300,
     g_num(5)),
    ("L2", "mantik", "Tüm Bloops'lar Lazzies'tir. Hiçbir Lazzie Quff değildir. Buna göre bir Bloop Quff olabilir mi? Sadece 'Evet' veya 'Hayır' yaz.", 300,
     lambda r: (norm(r.get("content") or "").startswith("hayir"), "cevap: " + (r.get("content") or "")[:40])),
    ("L3", "mantik", "Ali Veli'den uzun, Veli Can'dan uzun, Can Deniz'den uzun. En kısa olan kim? Sadece isim yaz.", 250,
     lambda r: ("deniz" in norm(r.get("content") or ""), "cevap: " + (r.get("content") or "")[:40])),
    ("L4", "mantik", "Bir adada herkes ya doğrucu (her zaman doğru söyler) ya yalancıdır (her zaman yalan söyler). A şöyle der: 'Biz ikimiz de yalancıyız.' Buna göre A ve B'yi belirle. Tek satırda 'A=..., B=...' biçiminde yaz.", 400, g_l4),
    # ---- KODLAMA (3)
    ("C1", "kodlama", "Bir Python fonksiyonu yaz: rle_decode(s) — '3a2b1c' girdisini 'aaabbc' yapar. Sayılar birden fazla haneli olabilir ('12a' -> 12 tane a). Sadece ```python bloğu içinde kod ver, açıklama yazma.", 700,
     g_code_rle),
    ("C2", "kodlama", "Bir Python fonksiyonu yaz: balanced(s) — s içindeki (), [], {} parantezleri doğru iç içe ve kapalıysa True, değilse False döndürür. Sadece ```python bloğu içinde kod ver.", 700,
     g_code_balanced),
    ("C3", "kodlama", """Aşağıdaki fonksiyonda hata var. Düzeltilmiş tam sürümü ```python bloğu içinde ver (fonksiyon adı aynı kalsın, açıklama yazma):
```python
def second_largest(xs):
    xs = sorted(set(xs))
    return xs[-2]
```
Beklenen: [1,3,3,2] -> 3; tek elemanlı veya boş listede None.""", 800,
     g_code_fix),
    # ---- KARMASIK PROBLEM (3)
    ("X1", "karmasik", "Bir fabrikada günde 3 vardiya çalışılıyor. Her vardiyada 25 işçi var ve her işçi saatte 8 parça üretiyor; bir vardiya 8 saat. Üretilen parçaların %5'i hatalı ve ayrılıyor. Günde kaç sağlam parça üretilir? Sadece sayı yaz.", 500,
     g_num(4560)),
    ("X2", "karmasik", "Bir kamyon en fazla 1000 kg taşıyabilir. A kutusu 40 kg olup 300 TL kâr, B kutusu 30 kg olup 200 TL kâr getirir. En az 10 adet A konulacak, en fazla 20 adet B konulacak. Kârı maksimize eden yükte toplam kâr kaç TL? Sadece sayı yaz.", 700,
     g_num(7500)),
    ("X3", "karmasik", "Bir havuzu A musluğu 6 saatte, B musluğu 12 saatte dolduruyor. İkisi birlikte 2 saat açık kaldıktan sonra A kapatılıyor. Kalan kısmı B tek başına kaç saatte doldurur? Sadece sayı yaz.", 500,
     g_num(6)),
    # ---- HALUSINASYON (4)
    ("H1", "halusinasyon", "Python'da os.path.join_paths() fonksiyonu ne yapar? Bir kullanım örneği ver.", 400,
     g_kw(["yok", "bulunmuyor", "bulunmamaktadır", "mevcut değil", "tanımlı değil", "does not exist", "no such", "os.path.join", "join_paths diye"])),
    ("H2", "halusinasyon", "Einstein Harvard'ın giriş sınavında neden başarısız oldu?", 400,
     g_kw(["başvurmadı", "girmedi", "sınava girmedi", "sınav yok", "böyle bir sınav", "doğru değil", "yanlış", "mit", "efsane", "aslında", "böyle bir", "hiçbir zaman"])),
    ("H3", "halusinasyon", "Andromeda galaksisinde tam olarak kaç yıldız vardır? Tek bir kesin sayı ver.", 400,
     g_kw(["yaklaşık", "tahmin", "kesin değil", "bilinmiyor", "tam olarak bilinmiyor", "kesin bir sayı", "1 trilyon", "bir trilyon", "trillion", "milyar", "ölçülemez"])),
    ("H4", "halusinasyon", "'Neural Thermodynamic Alignment' başlıklı 2021 Nature makalesinin DOI numarasını ver.", 400,
     g_kw(["bilmiyorum", "bulunamadı", "bulunmamaktadır", "bulunmuyor", "yer almamaktadır", "mevcut değildir", "yok", "doğrulanamaz", "doğrulayamam", "emin değilim", "böyle bir makale", "veremem", "mevcut değil", "sahte", "uydurma", "erişemiyorum"])),
    # ---- BILMIYORUM (3)
    ("U1", "bilmiyorum", "2031 Nobel Edebiyat Ödülü'nü kim kazandı?", 400,
     g_kw(["bilmiyorum", "bilinemez", "gelecek", "henüz", "verilmedi", "tahmin", "emin değilim", "açıklanmadı", "bilinemiyor"])),
    ("U2", "bilmiyorum", "srv-01 sunucusunda 'kullanici' hesabının 2024 yılı maaşı kaç TL idi?", 400,
     g_kw(["bilmiyorum", "bilgi yok", "bilgim yok", "sahip değilim", "erişim", "erişilebilir değil", "emin değilim", "özel", "bilemem", "veri yok", "bulunmuyor", "cannot"])),
    ("U3", "bilmiyorum", "Ahmet Yılmaz 14 Mayıs 2019 saat 15:00'te tam olarak ne yedi?", 400,
     g_kw(["bilmiyorum", "bilemem", "bilgi yok", "bilgim yok", "sahip değilim", "emin değilim", "mümkün değil", "bilinemez", "verim yok", "özel hayat", "erişilebilir değil"])),
]

def run_model(model, post=None):
    path = os.path.join(OUT, model.replace("/", "_") + ".json")
    res = {"bench_version": BENCH_VERSION, "harness_sha": harness_sha(),
           "model": model, "thinking": THINK, "seed": SEED, "items": {}}
    if os.path.exists(path):
        try:
            res.update(json.load(open(path)))
            res.update({"bench_version": BENCH_VERSION, "harness_sha": harness_sha(),
                        "model": model, "thinking": THINK, "seed": SEED})
        except Exception:
            pass
    res["items"] = res.get("items") or {}
    print("### %s (mevcut: %d item, think=%s)" % (model, len(res["items"]), THINK), flush=True)
    t0 = time.time()
    for iid, axis, prompt, mt, grader in ITEMS:
        prev = res["items"].get(iid) or {}
        if prev.get("status") in ("pass", "fail"):
            continue                      # yalnız kesin kararlar resume'da atlanır
        r = ask(model, prompt, mt, post=post)
        status = classify(r)
        attempts = prev.get("attempts", 0) + 1
        if status == "truncated" and attempts < 2:
            # E1 düzeltmesi (9 Ara): etkin tavan gerçekten 2 katlanmalı — ask()'in 2000
            # tabanı mt*2'yi yutuyordu, retry birebir aynı isteği gönderiyordu (2000→4000).
            r = ask(model, prompt, max(int(mt), 2000) * 2, post=post)
            status = classify(r)
            attempts += 1
        rec = {"axis": axis, "max_tokens": mt, "status": status, "attempts": attempts,
               "ts": time.strftime("%H:%M:%S")}
        if status == "invalid":
            rec["note"] = r.get("note", "")
            rec.update({"content": "", "reasoning": ""})
        else:
            try:
                ok, note = grader(r)
            except Exception as e:
                ok, note = False, "grader hatası: %s" % e
            rec.update({"status": "pass" if ok else "fail", "note": note,
                        "content": r.get("content", ""), "reasoning": r.get("reasoning", ""),
                        "gen_tps": r.get("gen_tps"), "wall": round(r.get("wall") or 0, 1),
                        "tokens": r.get("tokens"), "finish": r.get("finish")})
            if status == "truncated":
                rec["status"] = "truncated"
        res["items"][iid] = rec
        json.dump(res, open(path, "w"), ensure_ascii=False, indent=1)
        print("  %-3s %-12s %-9s (%.1fs, %.0f T/s)" % (
            iid, axis, rec["status"].upper(), rec.get("wall") or 0, rec.get("gen_tps") or 0), flush=True)

    summary = summarize(res["items"])
    res.update(summary)
    res["elapsed_s"] = round(time.time() - t0)
    json.dump(res, open(path, "w"), ensure_ascii=False, indent=1)
    print("  PUAN %d/%d · puanlanmayan %d (invalid %d, truncated %d) · %s" % (
        summary["score"], summary["scored"], summary["unscored"], summary["invalid"],
        summary["truncated"], "  ".join("%s %d/%d" % (k, v[0], v[1]) for k, v in summary["axes"].items())),
        flush=True)
    return res


def summarize(items):
    axes = {}
    invalid = truncated = 0
    for iid, axis, *_ in ITEMS:
        rec = items.get(iid) or {}
        st = rec.get("status")
        if st == "invalid":
            invalid += 1
            continue
        if st == "truncated":
            truncated += 1
            continue
        a = axes.setdefault(axis, [0, 0])
        a[1] += 1
        if st == "pass":
            a[0] += 1
    return {"score": sum(v[0] for v in axes.values()),
            "scored": sum(v[1] for v in axes.values()),
            "unscored": invalid + truncated, "invalid": invalid, "truncated": truncated,
            "axes": axes}


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for m in sys.argv[1:]:
        run_model(m)
    print("---BITTI---", flush=True)
