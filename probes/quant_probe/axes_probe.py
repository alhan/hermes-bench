#!/usr/bin/env python3
"""P4 — quant ariza eksenleri: kopya sadakati, aritmetik, uzunluk, baglam, kararlilik, tool argumani."""
import argparse
import json
import os

import llm
import tasks

REPS = {"f1_copy": 6, "f2_math": 6, "f4_length": 4, "f5_ctx": 6, "f7_stab": 10, "f8_tools": 8}


def model_slug(m):
    return m.lower().replace("-", "_").replace(".", "_")


def score_f8_expected(row, idx):
    exp_name, exp_args = tasks.F8_ITEMS[idx][1], tasks.F8_ITEMS[idx][2]
    sc = tasks.score_f8(row)
    name_ok = sc.get("call_name") == exp_name
    keys_ok = True
    vals_ok = True
    a = sc.get("args") or {}
    for k, v in exp_args.items():
        if k not in a:
            keys_ok = False
        elif isinstance(v, str):
            vals_ok = vals_ok and str(a[k]).strip().startswith(str(v)[:10])
        else:
            try:
                vals_ok = vals_ok and abs(float(a[k]) - float(v)) < 0.001
            except Exception:  # noqa: BLE001
                vals_ok = False
    ok = bool(name_ok and keys_ok and vals_ok and sc.get("args_parse") == "ok")
    sc.update({"expected_name": exp_name, "name_ok": name_ok, "keys_ok": keys_ok, "values_ok": vals_ok,
               "ok": 1 if ok else 0, "n_fields": 1})
    return sc


def run(model, out_dir, abort):
    path = os.path.join(out_dir, model_slug(model), "axes.jsonl")
    for tid, t in tasks.AXES.items():
        for rep in range(1, REPS[tid] + 1):
            if ("axes", "%s_%s" % (tid, rep), str(rep), "free") in llm.done_keys(path):
                continue
            if tid == "f8_tools":
                idx = (rep - 1) % len(tasks.F8_ITEMS)
                prompt = tasks.F8_ITEMS[idx][0]
                r = llm.call(model, prompt, temperature=0.7, abort_sec=min(abort, 240),
                             extra={"tools": tasks.TOOLS, "tool_choice": "auto",
                                    "chat_template_kwargs": {"enable_thinking": True}})
                sc = score_f8_expected(r, idx)
                obj, jmode = None, None
            else:
                r = llm.call(model, t["prompt"], temperature=0.7, schema=None, abort_sec=abort)
                obj, jmode = llm.parse_json(r["content_text"])
                sc = t["score"](obj, r) if t.get("score") else {}
                sc["json_mode"] = jmode
                sc["json_strict"] = jmode == "strict"
            row = {"phase": "axes", "task": "%s_%s" % (tid, rep), "axis": tid, "repeat": rep,
                   "arm": "free", "model": model, "json": obj,
                   **{k: r[k] for k in r if k not in ("reasoning_text", "content_text", "usage", "logprobs")},
                   **sc}
            llm.append_jsonl(path, row)
            print(json.dumps({k: row.get(k) for k in ("axis", "repeat", "model", "ok", "n_fields", "json_mode",
                                                      "reasoning_tokens_exact", "reasoning_sec", "total_sec",
                                                      "finish", "aborted")}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--abort-sec", type=int, default=900)
    a = ap.parse_args()
    for m in [x.strip() for x in a.models.split(",") if x.strip()]:
        run(m, a.out, a.abort_sec)
