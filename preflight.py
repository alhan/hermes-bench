"""preflight.py — koşu öncesi model hazırlık (yükleme) testi.

Her aşama başlamadan önce endpoint iki adımda yoklanır:

  1. GET  {base_url}/models            — endpoint ayakta mı, hangi modeller listeli (teşhis)
  2. POST {base_url}/chat/completions  — model gerçekten yanıt üretiyor mu (yetkili test, max_tokens=1)

Model hazır olana kadar `wait_ready` belirtilen süre boyunca bekler; süre dolduğunda
`NotReady` fırlatır. Böylece erişilemeyen bir model için her fazda 15 dakikalık
timeout'lar yakılmaz; koşu o model adına raporlanıp atlanır.
"""

import json
import os
import time
import urllib.error
import urllib.request

import yaml


MIN_CONTEXT = 64000


class NotReady(Exception):
    def __init__(self, phase, attempts, waited_sec):
        self.phase = phase
        self.attempts = attempts
        self.waited_sec = waited_sec
        super().__init__(f"model hazır değil ({phase}, {len(attempts)} deneme, {waited_sec:.0f}s)")


def _read_env_key(env_path, key):
    if not os.path.exists(env_path):
        return None
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def endpoint(model, profile_home):
    """(base_url, api_key) — custom için models.yaml, yerleşik provider için profil config.yaml."""
    if model.get("provider") == "custom":
        key = model.get("api_key")
        if not key and model.get("api_key_env"):
            key = _read_env_key(os.path.join(profile_home, ".env"), model["api_key_env"])
        return model["base_url"].rstrip("/"), key or "llama"

    env_key = model["provider"].upper().replace("-", "_") + "_API_KEY"
    key = _read_env_key(os.path.join(profile_home, ".env"), env_key)
    cfg_path = os.path.join(profile_home, "config.yaml")
    base_url = None
    if os.path.exists(cfg_path):
        with open(cfg_path) as f:
            cfg = yaml.safe_load(f) or {}
        m = cfg.get("model") or {}
        if m.get("provider") == model["provider"]:
            base_url = m.get("base_url")
    return (base_url or "").rstrip("/"), key


def _post(url, payload, key, timeout):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key or 'none'}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def _get(url, key, timeout):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key or 'none'}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def probe(model, profile_home, timeout=60.0):
    """Tek deneme. Döner: ok, detail, listed_models, latency_sec, http hataları."""
    base, key = endpoint(model, profile_home)
    out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model["id"],
           "model_id": model["model_id"], "base_url": base or "(bilinmiyor)",
           "ok": False, "detail": "", "listed": None, "list_error": None,
           "latency_sec": None}
    t0 = time.time()

    if not base:
        out["detail"] = "base_url bulunamadı (profil config.yaml'da provider eşleşmedi)"
        return out
    if model.get("provider") != "custom" and not key:
        out["detail"] = "API anahtarı yok (profil .env)"
        return out

    try:
        data = _get(base + "/models", key, timeout)
        entries = data.get("data", [])
        ids = [m.get("id") for m in entries]
        out["listed"] = ids
        for m in entries:
            if str(m.get("id", "")).lower() != model["model_id"].lower():
                continue
            ctx = m.get("context_length") or m.get("context_window")
            out["context_length"] = ctx
            if ctx and int(ctx) < MIN_CONTEXT:
                out["detail"] = (f"bağlam penceresi {int(ctx)} token, Hermes için en az "
                                 f"{MIN_CONTEXT} gerekli (llama-server: -c {MIN_CONTEXT})")
                out["latency_sec"] = round(time.time() - t0, 2)
                return out
            break
    except urllib.error.HTTPError as e:
        out["list_error"] = f"/models HTTP {e.code}"
    except Exception as e:  # bağlantı hatası / timeout
        out["detail"] = f"/models erişilemedi: {type(e).__name__}: {e}"
        out["latency_sec"] = round(time.time() - t0, 2)
        return out

    try:
        r = _post(base + "/chat/completions",
                  {"model": model["model_id"],
                   "messages": [{"role": "user", "content": "ping"}],
                   "max_tokens": 1, "temperature": 0, "stream": False},
                  key, timeout)
        choices = r.get("choices") or []
        if choices:
            out["ok"] = True
            out["detail"] = "yanıt alındı"
        else:
            out["detail"] = "completion yanıtı boş (choices yok)"
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()[:300]
        except Exception:
            pass
        out["detail"] = f"/chat/completions HTTP {e.code}: {body}".strip()
    except Exception as e:
        out["detail"] = f"/chat/completions erişilemedi: {type(e).__name__}: {e}"

    out["latency_sec"] = round(time.time() - t0, 2)
    return out


def wait_ready(model, phase, profile_home, timeout_s=600, interval_s=15,
               probe_timeout=60.0, log=print):
    """Hazır olana kadar bekle. Döner: (ok, attempts). Süre dolarsa ok=False."""
    t_start = time.time()
    deadline = t_start + max(0, timeout_s)
    attempts = []
    while True:
        r = probe(model, profile_home, timeout=probe_timeout)
        r["phase"] = phase
        r["elapsed_sec"] = round(time.time() - t_start, 1)
        attempts.append(r)
        if r["ok"]:
            log(f"  [preflight {phase}] hazır ({r['latency_sec']}s): {r['base_url']}")
            return True, attempts
        log(f"  [preflight {phase}] henüz hazır değil ({r['elapsed_sec']:.0f}s/{timeout_s:.0f}s): {r['detail']}")
        if time.time() >= deadline:
            return False, attempts
        time.sleep(max(0, min(interval_s, deadline - time.time())))


def check_or_raise(model, phase, profile_home, timeout_s=600, interval_s=15,
                   probe_timeout=60.0, log=print):
    ok, attempts = wait_ready(model, phase, profile_home, timeout_s, interval_s, probe_timeout, log)
    if not ok:
        raise NotReady(phase, attempts, attempts[-1].get("elapsed_sec") or 0)
    return attempts
