#!/usr/bin/env python3
"""Ortak LLM istemcisi: streaming, sinirsiz cikti butcesi, reasoning metrikleri.

Butce: max_tokens = n_ctx - prompt_tokens - 256  (llama-swap'ta --n-predict yok)
Kesme: token degil sure tabanli (abort_sec); kesilen satir 'time_abort' etiketlenir.
"""
import json
import os
import time
import urllib.error
import urllib.request

BASE = os.environ.get("QPROBE_BASE", "http://127.0.0.1:11435")
_ctx_cache = {}
TOK_FAIL = {"n": 0, "last": ""}


def _post(path, payload, timeout=3600):
    body = json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def model_ctx(model):
    if model in _ctx_cache:
        return _ctx_cache[model]
    d = json.loads(urllib.request.urlopen(BASE + "/v1/models", timeout=30).read())
    for m in d.get("data", []):
        if m.get("id") == model:
            n = int(m.get("context_length") or m.get("meta", {}).get("n_ctx") or 0)
            _ctx_cache[model] = n
            return n
    raise RuntimeError("model bulunamadi: %s" % model)


def n_tokens(model, text):
    """Kesin token sayimi (llama-swap: /upstream/<model>/tokenize); olmazsa char/3.5."""
    if not text:
        return 0
    for path in ("/upstream/%s/tokenize" % model, "/tokenize"):
        try:
            d = _post(path, {"model": model, "content": text}, timeout=120)
            toks = d.get("tokens")
            if isinstance(toks, list):
                return len(toks)
            if isinstance(toks, int):
                return toks
        except Exception as e:  # noqa: BLE001
            TOK_FAIL["n"] += 1
            TOK_FAIL["last"] = "%s %s" % (path, repr(e)[:160])
    return int(round(len(text) / 3.5))


def call(model, prompt, temperature=0.7, schema=None, schema_name="out",
         abort_sec=600, extra=None, want_logprobs=0):
    """Tek cagri. Donen satir: metin + zaman + token metrikleri."""
    n_ctx = model_ctx(model)
    p_tok = n_tokens(model, prompt) + 64          # chat template payi
    max_tokens = max(1024, n_ctx - p_tok - 256)

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if schema is not None:
        payload["response_format"] = {"type": "json_schema",
                                      "json_schema": {"name": schema_name, "schema": schema}}
    if want_logprobs:
        payload["logprobs"] = True
        payload["top_logprobs"] = want_logprobs
    if extra:
        payload.update(extra)

    body = json.dumps(payload).encode()
    req = urllib.request.Request(BASE + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    reasoning, content, args = [], [], []
    lp_items = []
    t_first_r = t_first_c = None
    n_r = n_c = 0
    finish = None
    usage = {}
    aborted = False
    buf = b""

    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            while True:
                if time.time() - t0 > abort_sec:
                    aborted = True
                    break
                line = r.readline()
                if not line:
                    break
                buf += line
                if not line.startswith(b"data: "):
                    continue
                chunk = line[6:].strip()
                if chunk == b"[DONE]":
                    break
                try:
                    d = json.loads(chunk)
                except Exception:  # noqa: BLE001
                    continue
                if d.get("usage"):
                    usage = d["usage"]
                ch = (d.get("choices") or [{}])[0]
                if ch.get("finish_reason"):
                    finish = ch["finish_reason"]
                dl = ch.get("delta") or {}
                if dl.get("reasoning_content"):
                    if t_first_r is None:
                        t_first_r = time.time() - t0
                    n_r += 1
                    reasoning.append(dl["reasoning_content"])
                if dl.get("content"):
                    if t_first_c is None:
                        t_first_c = time.time() - t0
                    n_c += 1
                    content.append(dl["content"])
                if want_logprobs:
                    for e in ((ch.get("logprobs") or {}).get("content") or []):
                        lp_items.append({"t": e.get("token"), "lp": e.get("logprob")})
                for tc in (dl.get("tool_calls") or []):
                    fn = tc.get("function") or {}
                    args.append({"name": fn.get("name"), "args": fn.get("arguments") or ""})
    except Exception as e:  # noqa: BLE001
        finish = finish or ("error:%s" % type(e).__name__)
        aborted = True
        TOK_FAIL["last"] = repr(e)[:200]

    dt = time.time() - t0
    rtext, ctext = "".join(reasoning), "".join(content)
    # tool_call arguman parcalarini index'e gore birlestir
    calls = {}
    for a in args:
        idx = 0
        calls.setdefault(idx, {"name": a["name"], "arguments": ""})
        if a["name"]:
            calls[idx]["name"] = a["name"]
        calls[idx]["arguments"] += a["args"]

    r_tok = n_tokens(model, rtext) if rtext else 0
    c_tok = n_tokens(model, ctext) if ctext else 0
    total_tok = usage.get("completion_tokens") or (r_tok + c_tok)

    if aborted and finish not in ("stop", "length"):
        finish = "time_abort"

    return {
        "t_model": model, "n_ctx": n_ctx, "prompt_tokens_est": p_tok,
        "max_tokens_sent": max_tokens, "temperature": temperature,
        "reasoning_text": rtext, "content_text": ctext,
        "reasoning_chars": len(rtext), "content_chars": len(ctext),
        "reasoning_tokens_exact": r_tok, "content_tokens_exact": c_tok,
        "reasoning_tokens_derived": max(0, (total_tok or 0) - c_tok),
        "completion_tokens_usage": usage.get("completion_tokens"),
        "prompt_tokens_usage": usage.get("prompt_tokens"),
        "reasoning_sec": round(t_first_c if t_first_c is not None else dt, 2),
        "ttft_reasoning_ms": int(t_first_r * 1000) if t_first_r is not None else None,
        "content_sec": round(dt - (t_first_c or 0), 2),
        "total_sec": round(dt, 2),
        "reasoning_tps": round(n_r / (t_first_c or dt), 1) if n_r else None,
        "content_tps": round(n_c / max(0.001, dt - (t_first_c or 0)), 1) if n_c else None,
        "n_reasoning_deltas": n_r, "n_content_deltas": n_c,
        "finish": finish, "aborted": aborted, "usage": usage,
        "tool_calls": list(calls.values()), "logprobs": lp_items,
    }


def call_retry(model, prompt, attempts=3, pause=6, **kw):
    """Sunucu kaynakli kopmalarda (finish None / error) yeniden dener; deneme sayisi satira yazilir."""
    last = None
    for i in range(1, attempts + 1):
        r = call(model, prompt, **kw)
        r["attempt"] = i
        last = r
        bad = str(r.get("finish")) in ("None", "null") or str(r.get("finish")).startswith("error")
        if not bad:
            return r
        time.sleep(pause * i)
    return last


def strip_fences(t):
    s = t.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    return s.strip()


def last_json(text):
    """Metnin sonundaki JSON'u bul (govdede baska suslu parantez olsa da)."""
    s = text.strip()
    i = s.rfind("{")
    j = s.rfind("[")
    if j > i:
        try:
            return json.loads(s[j:]), "tail_array"
        except Exception:  # noqa: BLE001
            pass
    while i != -1:
        try:
            return json.loads(s[i:]), "tail"
        except Exception:  # noqa: BLE001
            i = s.rfind("{", 0, i)
    return None, "invalid"


def parse_json(text):
    """(obj, mode): strict -> tum icerik tek JSON; salvage -> fence/slice/son-JSON."""
    s = text.strip()
    try:
        return json.loads(s), "strict"
    except Exception:  # noqa: BLE001
        pass
    s2 = strip_fences(s)
    try:
        return json.loads(s2), "fence"
    except Exception:  # noqa: BLE001
        pass
    i, j = s.find("{"), s.rfind("}")
    if i != -1 and j > i:
        try:
            return json.loads(s[i:j + 1]), "slice"
        except Exception:  # noqa: BLE001
            pass
    i, j = s.find("["), s.rfind("]")
    if i != -1 and j > i:
        try:
            return json.loads(s[i:j + 1]), "slice"
        except Exception:  # noqa: BLE001
            pass
    return last_json(s)


def append_jsonl(path, row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def done_keys(path, keys=("phase", "task", "repeat", "arm")):
    out = set()
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        out.add(tuple(str(r.get(k)) for k in keys))
    return out


def brief_text(path=None):
    """Ortak baglam blogu: dil testinin brief.md'si (ayni on ek -> prompt cache)."""
    p = path or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "lang_q", "brief.md")
    try:
        return open(p, encoding="utf-8").read()
    except Exception:  # noqa: BLE001
        return ""
