#!/usr/bin/env python3
"""Q4'un kopan 4 yazma hucresini retry'li yeniden kosar ve raporu tazeler."""
import json
import os

import llm
import tasks
import write_probe

RUN = "results/20261126"
M = "Qwen38-UD-Q4-KXL-nomtp-262k"
D = os.path.join(RUN, write_probe.model_slug(M))
F = os.path.join(D, "write.jsonl")

rows = [json.loads(l) for l in open(F, encoding="utf-8") if l.strip()]
keep, bad = [], []
for r in rows:
    (bad if str(r.get("finish")) == "None" else keep).append(r)
if bad:
    open(F.replace(".jsonl", ".broken.jsonl"), "a", encoding="utf-8").write(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in bad) + "\n")
    open(F, "w", encoding="utf-8").write("\n".join(json.dumps(r, ensure_ascii=False) for r in keep) + "\n")
print("ayrilan:", [(r["task"], r["repeat"]) for r in bad], flush=True)

brief = llm.brief_text()
spec = {"tr": tasks.TR_TASK, "en": tasks.EN_TASK, "short": tasks.SHORT_TASK}
for r in bad:
    task, mode, rep = r["task"].split("_")[0], r["task"].split("_")[1], r["repeat"]
    lang = "tr" if task in ("tr", "short") else "en"
    res = llm.call_retry(M, brief + spec[task], temperature=0.7, abort_sec=600,
                         extra={"chat_template_kwargs": {"enable_thinking": mode == "think"}})
    obj, jmode = llm.parse_json(res["content_text"])
    sc = tasks.score_write(lang, obj, res)
    row = {"phase": "write", "task": "%s_%s" % (task, mode), "mode": mode, "arm": "free", "repeat": rep,
           "model": M, "json_mode": jmode,
           "json_ok": jmode in ("strict", "tail", "tail_array") or (jmode == "slice" and isinstance(obj, dict)),
           "json": obj if jmode != "invalid" else None,
           **{k: res[k] for k in res if k not in ("reasoning_text", "content_text", "usage", "logprobs")}, **sc}
    llm.append_jsonl(F, row)
    write_probe.dump(D, "%s_%s_r%d" % (task, mode, rep), res)
    print(json.dumps({"task": row["task"], "rep": rep, "words": row.get("words"), "finish": res["finish"],
                      "attempt": res.get("attempt"), "rtok": res["reasoning_tokens_exact"],
                      "sec": res["total_sec"]}, ensure_ascii=False), flush=True)
print("BITTI", flush=True)
