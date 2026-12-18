#!/usr/bin/env python3
"""P2 — JSON bataryasi (j1..j8), iki kol: free (talimat) ve grammar (json_schema)."""
import argparse
import json
import os

import llm
import tasks

FREE_REPS = {"j4": 4}
GRAMMAR_TASKS = {"j2": 4, "j4": 4, "j7": 4}


def model_slug(m):
    return m.lower().replace("-", "_").replace(".", "_")


def one(model, tid, arm, rep, out_dir, abort):
    t = tasks.JSON_TASKS[tid]
    path = os.path.join(out_dir, model_slug(model), "json.jsonl")
    if ("json", "%s_%s" % (tid, arm), str(rep), arm) in llm.done_keys(path):
        return
    schema = t["schema"] if arm == "grammar" else None
    r = llm.call(model, t["prompt"], temperature=0.7, schema=schema, schema_name=tid, abort_sec=abort)
    obj, jmode = llm.parse_json(r["content_text"])
    sc = t["score"](obj, r) if t.get("score") else {}
    row = {"phase": "json", "task": "%s_%s" % (tid, arm), "json_task": tid, "arm": arm, "repeat": rep,
           "model": model, "json_mode": jmode, "json_strict": jmode == "strict",
           "json_salvaged": jmode in ("strict", "fence", "slice"),
           "json": obj if jmode != "invalid" else None,
           **{k: r[k] for k in r if k not in ("reasoning_text", "content_text", "usage", "logprobs")}, **sc}
    llm.append_jsonl(path, row)
    d = os.path.join(out_dir, model_slug(model), "txt")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "%s_%s_r%d.md" % (tid, arm, rep)), "w", encoding="utf-8").write(
        r["content_text"] or r["reasoning_text"])
    print(json.dumps({k: row.get(k) for k in ("task", "repeat", "model", "json_mode", "ok", "n_fields",
                                              "reasoning_tokens_exact", "reasoning_sec", "total_sec",
                                              "finish", "aborted")}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--abort-sec", type=int, default=900)
    a = ap.parse_args()
    for m in [x.strip() for x in a.models.split(",") if x.strip()]:
        for tid, t in tasks.JSON_TASKS.items():
            for rep in range(1, FREE_REPS.get(tid, 6) + 1):
                one(m, tid, "free", rep, a.out, a.abort_sec)
        for tid, n in GRAMMAR_TASKS.items():
            for rep in range(1, n + 1):
                one(m, tid, "grammar", rep, a.out, a.abort_sec)
