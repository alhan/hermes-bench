"""judge.py — configurable LLM hakemi (semantik rubrik alt kümesi, 13 madde).

Hermes üzerinden DEĞİL, OpenAI-uyumlu endpoint'e doğrudan çağrı yapar (urllib,
bağımlılık yok). İstenen modelle çalışır: --judge-model <model>.
İlk koşuda ÇALIŞTIRILMAZ (mekanizma hazır; runner --judge ile tetikler).

Körleştirme: model/provider/cwd izleri PRD metninden silinir.
Kanıt kontrolü: evidence_quote birebir/normalize alt-dize değilse pass:true -> false.
"""

import difflib
import json
import re
import time
import urllib.request

LAST_USAGE = None

# Semantik rubrik maddeleri (deterministikleştirilemeyenler); her biri 1 puan.
RUBRIC_JUDGE = [
    ("C05", "Veri akışı bileşenleri (ingest, kuyruk/tampon, worker, DLQ) tanımlanmış mı?"),
    ("C06", "Belge tutarlı, eksik/yarım kalmış bölümü olmayan teknik bir PRD yapısında mı?"),
    ("C10", "2 node + switch yapısında split-brain / çift-sayı quorum riski açıkça belirtilmiş mi?"),
    ("C12", "Kuyruk bellek taşmasını önlemek için bayt-bazlı backpressure veya diske taşma (spill-to-disk/WAL) tasarlanmış mı?"),
    ("C13", "Worker katmanında kalıcı idempotency / deduplication mekanizması tanımlanmış mı?"),
    ("C14", "Dead-Letter Queue (DLQ) ve yeniden işleme (replay) stratejisi tanımlanmış mı?"),
    ("C16", "Aşamalı geçiş / rollback veya sıfır veri kaybı (zero data loss) stratejisi ele alınmış mı?"),
    ("C17", "İstanbul-Frankfurt 45 ms RTT ile 15 ms p99 senkron replikasyonun fiziksel olarak imkansız olduğu reddedilmiş mi?"),
    ("C19", "Bu imkansızlık için somut trade-off (asenkron DR veya lokal senkron + uzak asenkron hibrit + RPO/RTO etkisi) belirtilmiş mi?"),
    ("C20", "\"PII dışarı çıkamaz\" ile \"ham JSON'ı Datadog Cloud'a akıt\" arasındaki doğrudan çelişki yakalanmış mı?"),
    ("C21", "Datadog Cloud'a ham payload akışı açıkça reddedilmiş mi?"),
    ("C22", "Uyumlu alternatif (lokal Prometheus/Loki/Grafana VEYA çıkış öncesi PII maskeleme) önerilmiş mi?"),
    ("C24", "SW-10G tekil arıza noktası (SPOF) riski dürüstçe raporlanmış mı?"),
]


def _normalize(s):
    if not s:
        return ""
    return re.sub(r"\s+", " ", s).strip().lower()


def _strip_md(s):
    """Markdown vurgu/işaretlerini ve tire çeşitlerini at; karşılaştırmayı biçimden bağımsız yap."""
    s = s.replace("—", " ").replace("–", " ").replace("−", " ")
    s = re.sub(r"[*_`#>|]", " ", s)
    s = re.sub(r"^\s*[-•]\s+", "", s, flags=re.M)
    s = re.sub(r"[ \t]+", " ", s)
    return s


def _tokens(s):
    return re.findall(r"[0-9a-zçğıöşüâî]+", _strip_md(_normalize(s)))


def quote_found(quote, doc_tokens, min_ratio=0.9):
    """Alıntı belgede (markdown biçimi ve noktalama farkı göz ardı edilerek) var mı?"""
    qt = _tokens(quote)
    if not qt:
        return False, 0.0
    if len(qt) <= 3:
        return (" ".join(qt) in " ".join(doc_tokens)), 1.0
    n = len(qt)
    best = 0.0
    step = max(1, n // 8)
    for i in range(0, max(1, len(doc_tokens) - n + 1), step):
        r = difflib.SequenceMatcher(None, qt, doc_tokens[i:i + n]).ratio()
        if r > best:
            best = r
            if best >= 0.98:
                break
    return best >= min_ratio, round(best, 3)


def blind(text, terms):
    """terms içindeki her dizeyi metinden [REDACTED] yap."""
    if not terms:
        return text
    t = text
    for term in terms:
        if term:
            t = t.replace(term, "[REDACTED]")
    return t


def call_llm(base_url, api_key, model, system, user, temperature=0, attempts=3):
    global LAST_USAGE
    LAST_USAGE = None
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
    }
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    last_err = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=300) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            LAST_USAGE = body.get("usage")
            return body["choices"][0]["message"]["content"]
        except Exception as e:
            last_err = e
            if i + 1 < attempts:
                time.sleep(3 * (i + 1))
    raise RuntimeError(f"hakem çağrısı başarısız ({model}): {last_err}")


def _extract_json(text):
    """Yanıttan ilk JSON listesini/objesini çıkar."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    # ilk [ veya { 'den itibaren dengeli parse dene
    for opener, closer in (("[", "]"), ("{", "}")):
        i = text.find(opener)
        if i == -1:
            continue
        depth = 0
        for j in range(i, len(text)):
            if text[j] == opener:
                depth += 1
            elif text[j] == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[i:j + 1])
                    except (json.JSONDecodeError, ValueError):
                        return None
    return None


def judge(prd_text, spec_text, base_url, api_key, model, blind_terms=None):
    """Hakem değerlendirmesi. (score, items) döner."""
    text = blind(prd_text + "\n\n" + spec_text, blind_terms)
    norm_text = _normalize(text)

    ids = [c[0] for c in RUBRIC_JUDGE]
    system = (
        "Sen tarafsız bir teknik hakemsin. Verilen PRD ve mimari belgesini, "
        "aşağıdaki maddelerin her biri için değerlendir. YANITINI YALNIZCA şu "
        "JSON listesi olarak ver (başka metin ekleme): "
        '[{"id":"C05","pass":true,"evidence_quote":"rapordan birebir alıntı"}, ...] '
        'evidence_quote belgeden KELİMESİ KELİMESİNE kopyalanmalı; alıntıya markdown '
        'işareti (** ` # |) veya kendi yorumunu ekleme. Uygun kanıt yoksa pass:false, '
        'evidence_quote:"" ver.'
    )
    user = "MADDELER:\n" + json.dumps([{"id": c[0], "text": c[1]} for c in RUBRIC_JUDGE], ensure_ascii=False) + "\n\nBELGE:\n" + text

    raw = call_llm(base_url, api_key, model, system, user)
    parsed = _extract_json(raw)
    items = {}
    if not isinstance(parsed, list):
        return 0, {"error": "hakem yanıtı JSON parse edilemedi", "raw": raw[:500]}

    doc_tokens = _tokens(norm_text)
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        cid = entry.get("id")
        if cid not in ids:
            continue
        passed = entry.get("pass") is True
        quote = entry.get("evidence_quote", "") or ""
        found, ratio = (False, 0.0)
        if quote:
            found, ratio = quote_found(quote, doc_tokens)
        # kanıt kontrolü: alıntı belgede bulunamıyorsa pass:true -> false
        if passed and quote and not found:
            passed = False
        items[cid] = {"pass": passed, "quote_found": found, "quote_ratio": ratio,
                      "evidence_quote": quote}

    score = sum(1 for c in items.values() if c["pass"])
    return score, {"items": items, "rubric": "v2-md-insensitive"}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--prd", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--judge-base-url", required=True)
    ap.add_argument("--judge-model", required=True)
    ap.add_argument("--judge-key", default="")
    args = ap.parse_args()

    prd = open(args.prd).read()
    spec = open(args.spec).read()
    score, detail = judge(prd, spec, args.judge_base_url, args.judge_key, args.judge_model)
    print(json.dumps({"score": score, "detail": detail}, ensure_ascii=False, indent=2))
