"""process_report.py — ajan süreç profili: hangi tool kaç kez, nerede boşa gitti.

Skordan bağımsız çalışır: kayıtlı koşunun `state.db` oturumlarını okur, faz bazında
tool dağılımını, hatalı/boşa çağrıları ve hata sınıflarını çıkarır. Model çağrısı yapmaz.

Kullanım:
  .venv/bin/python process_report.py --run-id canary_v13_20261209
"""

import argparse
import glob
import json
import os
import re
import sqlite3
import sys

import runner

DB = os.path.join(runner.profile_home("bench"), "state.db")
PROTECTED = ("tests/", "/tests/", "input/", "diff_v1_v2")


def _tool_calls(raw):
    try:
        calls = json.loads(raw or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    out = []
    for c in calls if isinstance(calls, list) else []:
        fn = (c or {}).get("function") or {}
        out.append({
            "id": c.get("call_id") or c.get("id"),
            "name": fn.get("name") or "?",
            "args": fn.get("arguments") or "",
        })
    return out


def _result_state(content):
    text = content or ""
    if text.lstrip().startswith("BLOCKED") or "BLOCKED:" in text[:400]:
        return "blocked"
    try:
        d = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return "ok"
    if not isinstance(d, dict):
        return "ok"
    if d.get("not_found") is True or d.get("success") is False:
        return "failed"
    if d.get("error"):
        return "failed"
    if "exit_code" in d and d.get("exit_code") not in (0, None):
        return "failed"
    return "ok"


def _missing_paths(content, workdir):
    """'No such file' diyen çağrıdaki yol adayları; her aday workdir'e göre çözülür."""
    cands = []
    for m in re.finditer(r"([\w./~-]+): No such file or directory", content or ""):
        p = m.group(1)
        if "/" not in p and "." not in p:
            continue
        if p not in cands:
            cands.append(p)
    out = []
    for p in cands:
        full = p if os.path.isabs(p) else os.path.join(workdir, p)
        out.append({"path": p, "exists": os.path.exists(full)})
    return out


def profile_model(run_dir, model):
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    phases = {}
    totals = {"tool": {}, "failed_tool": {}, "blocked": 0, "failed": 0, "calls": 0,
              "batches_multi": 0, "distinct": 0, "repeat_after_fail": 0,
              "path_errors": 0, "cwd_errors": 0, "hallucinated": 0,
              "artefact_writes": 0, "turns_after_first_fail": 0}

    for phase_dir in sorted(glob.glob(os.path.join(run_dir, model, "run*", "*"))):
        tel_path = os.path.join(phase_dir, "telemetry.json")
        if not os.path.isdir(phase_dir) or not os.path.exists(tel_path):
            continue
        phase = os.path.basename(phase_dir)
        tel = json.load(open(tel_path))
        workdir = os.path.join(phase_dir, "work")
        rows = db.execute(
            "select id, role, content, tool_calls, tool_call_id, tool_name from messages"
            " where session_id=? order by id", (tel.get("session_id"),)).fetchall()

        calls, results, ptool, pfail = [], {}, {}, {}
        for mid, role, content, tcs, tcid, _tname in rows:
            if role == "assistant" and tcs:
                batch = _tool_calls(tcs)
                if len(batch) > 1:
                    totals["batches_multi"] += 1
                for c in batch:
                    calls.append((mid, c["name"], c["args"], c["id"]))
            elif role == "tool" and tcid:
                results[tcid] = content

        failed_keys, errors = set(), []
        for i, (mid, name, args, cid) in enumerate(calls):
            state = _result_state(results.get(cid))
            ptool[name] = ptool.get(name, 0) + 1
            totals["calls"] += 1
            totals["tool"][name] = totals["tool"].get(name, 0) + 1
            if state == "ok":
                continue
            if state == "blocked":
                totals["blocked"] += 1
                continue
            totals["failed"] += 1
            pfail[name] = pfail.get(name, 0) + 1
            totals["failed_tool"][name] = totals["failed_tool"].get(name, 0) + 1
            if (name, args) in failed_keys:
                totals["repeat_after_fail"] += 1
                errors.append({"i": i, "tool": name, "class": "tekrar"})
                continue
            failed_keys.add((name, args))
            missing = _missing_paths(results.get(cid), workdir)
            if missing:
                exists = any(m["exists"] for m in missing)
                cls = "cwd/yanlis_yol" if exists else "hayali_yol"
                totals["path_errors"] += 1
                totals["cwd_errors" if exists else "hallucinated"] += 1
                errors.append({"i": i, "tool": name, "class": cls, "path": missing[0]["path"]})
            elif name in ("write_file", "patch") and any(p in args for p in PROTECTED):
                totals["artefact_writes"] += 1
                errors.append({"i": i, "tool": name, "class": "artefakt"})
            else:
                errors.append({"i": i, "tool": name, "class": "diger"})

        after = 0
        if errors:
            first_id = calls[errors[0]["i"]][0]
            after = sum(1 for mid, role, content, tcs, *_ in rows
                        if mid > first_id and role == "assistant" and (tcs or content))
            totals["turns_after_first_fail"] += after

        phases[phase] = {"turns": tel.get("total_turns"), "wall_sec": tel.get("wall_time_sec"),
                         "tool_calls": len(calls), "tools": ptool, "failed_tool": pfail,
                         "errors": errors, "turns_after_first_fail": after}

    totals["distinct"] = len(totals["tool"])
    db.close()
    return {"model": model, "totals": totals, "phases": phases}


def print_table(profile):
    t = profile["totals"]
    print(f"\n{profile['model']}")
    print(f"  çağrı {t['calls']} · hatalı {t['failed']} · blok {t['blocked']} · "
          f"tekrar {t['repeat_after_fail']} · cwd {t['cwd_errors']} · hayali {t['hallucinated']} · "
          f"artefakt {t['artefact_writes']} · çoklu-batch {t['batches_multi']} · "
          f"ilk hatadan sonra {t['turns_after_first_fail']} tur")
    for name, n in sorted(t["tool"].items(), key=lambda x: (-x[1], x[0])):
        bad = t["failed_tool"].get(name, 0)
        print(f"    {name:20} {n:4}  hatalı {bad}")
    for ph, d in profile["phases"].items():
        cls = {}
        for e in d["errors"]:
            cls[e["class"]] = cls.get(e["class"], 0) + 1
        detail = ", ".join(f"{k}={v}" for k, v in sorted(cls.items())) or "-"
        print(f"  {ph:4} tool {d['tool_calls']:3} · {d['turns']:3} tur · "
              f"{d['wall_sec']:6.1f}s · hata: {detail}")
        top = ", ".join(f"{k} {v}" for k, v in sorted(d["tools"].items(), key=lambda x: -x[1])[:4])
        print(f"       araçlar: {top}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    run_dir = os.path.join(runner.RESULTS, args.run_id)
    out = {}
    for model_dir in sorted(glob.glob(os.path.join(run_dir, "*"))):
        if not os.path.isdir(model_dir):
            continue
        mid = os.path.basename(model_dir)
        if args.only and args.only not in mid:
            continue
        out[mid] = profile_model(run_dir, mid)
        print_table(out[mid])
    path = os.path.join(run_dir, "process_profile.json")
    with open(path, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n{path}")


if __name__ == "__main__":
    sys.exit(main())
