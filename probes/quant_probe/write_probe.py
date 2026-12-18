#!/usr/bin/env python3
"""P3 — uzun/orta yazma, sinirsiz butce. reasoning token + saniye birinci sinif metrik."""
import argparse
import json
import os
import sys

import llm
import tasks

HERE = os.path.dirname(os.path.abspath(__file__))


def run(model, repeats, out_dir, modes=("think", "nothink"), abort=600):
    brief = llm.brief_text()
    spec = [("tr", tasks.TR_TASK, "tr"), ("en", tasks.EN_TASK, "en"), ("short", tasks.SHORT_TASK, "tr")]
    for task, text, lang in spec:
        n = repeats if task != "short" else max(repeats, 5)
        for mode in modes:
            if task == "short" and mode == "nothink":
                continue
            for i in range(1, n + 1):
                path = os.path.join(out_dir, model_slug(model), "write.jsonl")
                key = ("write", task + "_" + mode, str(i), "free")
                if key in llm.done_keys(path, keys=("phase", "task", "repeat", "arm")):
                    continue
                extra = {"chat_template_kwargs": {"enable_thinking": mode == "think"}}
                r = llm.call(model, brief + text, temperature=0.7, abort_sec=abort, extra=extra)
                sc = tasks.score_write(lang, None, r)
                obj, jmode = llm.parse_json(r["content_text"])
                row = {"phase": "write", "task": task + "_" + mode, "mode": mode, "arm": "free",
                       "repeat": i, "model": model, "json_mode": jmode,
                       "json_ok": jmode in ("strict", "tail", "tail_array") or (jmode == "slice" and isinstance(obj, dict)),
                       "json": obj if jmode != "invalid" else None,
                       **{k: r[k] for k in r if k not in ("reasoning_text", "content_text", "usage", "logprobs")},
                       **sc}
                llm.append_jsonl(path, row)
                dump(os.path.join(out_dir, model_slug(model)), "%s_%s_r%d" % (task, mode, i), r)
                log(row)


def model_slug(m):
    return m.lower().replace("-", "_").replace(".", "_")


def dump(d, name, r):
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, name + ".md"), "w", encoding="utf-8").write(r["content_text"])
    open(os.path.join(d, name + ".reasoning.md"), "w", encoding="utf-8").write(r["reasoning_text"])


def log(row):
    print(json.dumps({k: row.get(k) for k in ("phase", "task", "repeat", "model", "reasoning_tokens_exact",
                                              "reasoning_sec", "content_tokens_exact", "words", "json_ok",
                                              "total_sec", "finish", "aborted")}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--out", required=True)
    ap.add_argument("--abort-sec", type=int, default=600)
    ap.add_argument("--modes", default="think,nothink")
    a = ap.parse_args()
    for m in [x.strip() for x in a.models.split(",") if x.strip()]:
        run(m, a.repeats, a.out, modes=tuple(a.modes.split(",")), abort=a.abort_sec)
