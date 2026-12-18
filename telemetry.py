"""telemetry.py — Hermes state.db'den deterministik telemetri çıkarımı.

Tek kaynak: koşunun geçici HERMES_HOME'undaki state.db (sessions/messages/
session_model_usage tabloları). Model/LLM kullanmaz; tamamen sqlite + json.

Metricler (PRD §5):
  total_turns, tool_calls_total, tool_calls_failed, same_error_repeat_count,
  hallucinated_path_or_param_count, wall_time_sec, prompt_tokens,
  completion_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
  api_call_count, cost_usd, end_reason, terminated_by_timeout, hit_max_turns.

hallucinated_path_or_param_count (karar C):
  Çalışma dizini İÇİNDE olup var OLMAYAN bir dosya yolunu referans eden okuma-
  erişimli tool çağrısı (read_file/search_files/patch/vision_analyze/skill_view)
  + "No such file or directory" ile başarısız terminal çağrısı sayısı.
  Dizin yolu (read_file ile dizin listeleme) ve ajanın kendi oluşturduğu yol
  (write_file/patch hedefi) sayılmaz — bunlar "hayali yol" değildir.
  Olay dökümü `hallucinated_events` alanında (tool, path, kind).

Ek alanlar (v2 telemetri, 6 Aralık 2026):
  tool_calls_blocked       : harness'ın reddettiği çağrı (single-query modunda
                             execute_code / python3 -c "BLOCKED"); model kusuru değil
  tool_calls_failed_model  : tool_calls_failed − tool_calls_blocked
  prompt_tokens_fresh      : prompt_tokens − cache_read_tokens (yeni işlenen bağlam)
  ctx_per_call             : prompt_tokens / api_call_count (çağrı başına bağlam)
  output_tokens_per_turn   : completion_tokens / total_turns
  cache_hit_ratio          : cache_read_tokens / prompt_tokens
  reasoning_share          : reasoning_tokens / completion_tokens
"""

import json
import os
import sqlite3

# Okuma-erişimli tool -> yol argümanı adları
_PATH_TOOLS = {
    "read_file": ("path",),
    "search_files": ("path",),
    "patch": ("path",),
    "vision_analyze": ("image_url",),
    "skill_view": ("file_path",),
}

# Ajanın kendi ürettiği yollar (hayali yol sayılmaz)
_CREATING_TOOLS = {
    "write_file": ("path",),
    "patch": ("path",),
}

_ERROR_KEYS = ("error", "exception", "traceback")


def _parse_json(s):
    if not s:
        return None
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None


def _tool_result_failed(content_json):
    if not isinstance(content_json, dict):
        return False
    if content_json.get("success") is False:
        return True
    if content_json.get("not_found") is True:
        return True
    if "exit_code" in content_json and content_json["exit_code"] not in (0, None):
        return True
    for k in _ERROR_KEYS:
        if k in content_json and content_json[k]:
            return True
    return False


def _resolve_path(path, cwd):
    if not isinstance(path, str):
        return None
    if path.startswith(("http://", "https://", "data:")):
        return None
    p = os.path.expanduser(path)
    if not os.path.isabs(p):
        base = cwd if cwd else "/"
        p = os.path.join(base, p)
    return os.path.abspath(p)


def _snapshot(workdir):
    """Çalışma dizinindeki dosyalar VE dizinler (dizin listeleme meşru bir çağrıdır)."""
    files = set()
    if not workdir or not os.path.isdir(workdir):
        return files
    files.add(os.path.abspath(workdir))
    for root, dirs, fnames in os.walk(workdir):
        for dn in dirs:
            files.add(os.path.abspath(os.path.join(root, dn)))
        for fn in fnames:
            files.add(os.path.abspath(os.path.join(root, fn)))
    return files


def _signature(name, args):
    try:
        a = json.dumps(args, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        a = str(args)
    return f"{name}:{a}"


def parse_state_db(db_path, workdir=None, cwd=None, wall_time_sec=None, source=None, session_id=None):
    db_path = os.path.abspath(db_path)
    out = {
        "session_id": None,
        "model": None,
        "total_turns": 0,
        "message_count": 0,
        "tool_calls_total": 0,
        "tool_calls_failed": 0,
        "tool_calls_blocked": 0,
        "tool_calls_failed_model": 0,
        "same_error_repeat_count": 0,
        "hallucinated_path_or_param_count": 0,
        "hallucinated_events": [],
        "wall_time_sec": wall_time_sec,
        "prompt_tokens": 0,
        "prompt_tokens_fresh": 0,
        "completion_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "reasoning_tokens": 0,
        "reasoning_chars": 0,
        "reasoning_tokens_est": 0,
        "api_call_count": 0,
        "ctx_per_call": None,
        "output_tokens_per_turn": None,
        "cache_hit_ratio": None,
        "reasoning_share": None,
        "cost_usd": None,
        "end_reason": None,
        "terminated_by_timeout": False,
        "hit_max_turns": False,
        "last_assistant_text": None,
    }

    if not os.path.exists(db_path):
        return out

    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    if session_id:
        row = cur.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    elif cwd:
        row = cur.execute(
            "SELECT * FROM sessions WHERE cwd=? ORDER BY started_at DESC LIMIT 1",
            (cwd,),
        ).fetchone()
    elif source:
        row = cur.execute(
            "SELECT * FROM sessions WHERE source=? ORDER BY started_at DESC LIMIT 1",
            (source,),
        ).fetchone()
    else:
        row = cur.execute(
            "SELECT * FROM sessions ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    if row is None:
        con.close()
        return out

    out["session_id"] = row["id"]
    out["model"] = row["model"]
    out["end_reason"] = row["end_reason"]
    out["tool_calls_total"] = row["tool_call_count"] or 0
    out["api_call_count"] = row["api_call_count"] or 0
    out["prompt_tokens"] = (row["input_tokens"] or 0) + (row["cache_read_tokens"] or 0)
    out["completion_tokens"] = row["output_tokens"] or 0
    out["cache_read_tokens"] = row["cache_read_tokens"] or 0
    out["cache_write_tokens"] = row["cache_write_tokens"] or 0
    out["reasoning_tokens"] = row["reasoning_tokens"] or 0
    out["cost_usd"] = row["actual_cost_usd"] if row["actual_cost_usd"] is not None else row["estimated_cost_usd"]

    if row["started_at"] and row["ended_at"]:
        out["wall_time_sec"] = round(row["ended_at"] - row["started_at"], 2)

    if cwd is None:
        cwd = row["cwd"]

    messages = cur.execute(
        "SELECT role, tool_name, tool_calls, content, reasoning_content FROM messages "
        "WHERE session_id=? ORDER BY timestamp, id",
        (row["id"],),
    ).fetchall()
    con.close()

    existing = _snapshot(workdir)
    workdir_abs = os.path.abspath(workdir) if workdir else None

    assistant_count = 0
    hallucinated = 0
    hallucinated_events = []
    blocked = 0
    reasoning_chars = 0
    created_paths = set()
    failed_sig = {}
    pending_sigs = []
    last_text = None

    for m in messages:
        if m["role"] == "assistant":
            assistant_count += 1
            if m["content"]:
                last_text = m["content"]
            reasoning_chars += len(m["reasoning_content"] or "")
            calls = _parse_json(m["tool_calls"])
            pending_sigs = []
            if isinstance(calls, list):
                for call in calls:
                    if not isinstance(call, dict):
                        continue
                    fn = call.get("function", {}) or {}
                    name = fn.get("name", "")
                    args = _parse_json(fn.get("arguments")) or {}
                    sig = _signature(name, args)
                    pending_sigs.append(sig)
                    # ajanın kendi ürettiği yolu kaydet (sonradan silinse bile hayali değil)
                    if name in _CREATING_TOOLS and isinstance(args, dict):
                        for argname in _CREATING_TOOLS[name]:
                            rp = _resolve_path(args.get(argname), cwd)
                            if rp:
                                created_paths.add(rp)
                    if name in _PATH_TOOLS:
                        for argname in _PATH_TOOLS[name]:
                            p = args.get(argname) if isinstance(args, dict) else None
                            resolved = _resolve_path(p, cwd)
                            if not resolved or not workdir_abs or not resolved.startswith(workdir_abs):
                                continue
                            if resolved in existing or resolved in created_paths:
                                continue
                            hallucinated += 1
                            if len(hallucinated_events) < 50:
                                hallucinated_events.append({"tool": name, "path": str(p)})
                            break  # bir çağrı bir kez sayılır
        elif m["role"] == "tool":
            sig = pending_sigs.pop(0) if pending_sigs else None
            raw = m["content"] or ""
            content = _parse_json(raw)
            if "BLOCKED" in raw:
                blocked += 1
            if _tool_result_failed(content):
                out["tool_calls_failed"] += 1
                if sig:
                    failed_sig[sig] = failed_sig.get(sig, 0) + 1
                if m["tool_name"] == "terminal" and "No such file or directory" in raw:
                    hallucinated += 1
                    if len(hallucinated_events) < 50:
                        hallucinated_events.append({"tool": "terminal", "path": raw[:200]})

    out["total_turns"] = assistant_count
    out["message_count"] = len(messages)
    out["same_error_repeat_count"] = sum(1 for c in failed_sig.values() if c >= 3)
    out["hallucinated_path_or_param_count"] = hallucinated
    out["hallucinated_events"] = hallucinated_events
    out["tool_calls_blocked"] = blocked
    out["tool_calls_failed_model"] = max(0, out["tool_calls_failed"] - blocked)
    out["prompt_tokens_fresh"] = max(0, out["prompt_tokens"] - out["cache_read_tokens"])
    if out["api_call_count"]:
        out["ctx_per_call"] = round(out["prompt_tokens"] / out["api_call_count"])
    if out["total_turns"]:
        out["output_tokens_per_turn"] = round(out["completion_tokens"] / out["total_turns"])
    if out["prompt_tokens"]:
        out["cache_hit_ratio"] = round(out["cache_read_tokens"] / out["prompt_tokens"], 3)
    if out["completion_tokens"]:
        out["reasoning_share"] = round(out["reasoning_tokens"] / out["completion_tokens"], 3)
    # reasoning_content metni her modelde dolu; usage.reasoning_tokens yerel endpointlerde 0 geliyor
    out["reasoning_chars"] = reasoning_chars
    out["reasoning_tokens_est"] = round(reasoning_chars / 4) if reasoning_chars else 0
    if last_text:
        out["last_assistant_text"] = last_text[:20000]

    if out["end_reason"] in ("timeout", "idle_timeout", "run_budget"):
        out["terminated_by_timeout"] = True
    if out["end_reason"] in ("max_turns", "turn_limit"):
        out["hit_max_turns"] = True

    return out


if __name__ == "__main__":
    import pprint
    pprint.pprint(parse_state_db(os.path.expanduser("~/.hermes/state.db")))
