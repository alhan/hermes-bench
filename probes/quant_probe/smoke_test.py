#!/usr/bin/env python3
"""Duman testi: 5 cagri ile boru hattini dogrular (sonuc dosyasina yazmaz)."""
import json
import sys

import axes_probe
import llm
import tasks

M = sys.argv[1] if len(sys.argv) > 1 else "Qwen38-UD-Q2-KXL-nomtp-262k"
print("MODEL", M, "ctx", llm.model_ctx(M))
print("log corpus prompt token:", llm.n_tokens(M, tasks.LOG_TEXT))

# j1 free
r = llm.call(M, tasks.JSON_TASKS["j1"]["prompt"], temperature=0.7, abort_sec=300)
obj, mode = llm.parse_json(r["content_text"])
print("\nj1 free mode=%s score=%s rtok=%s rsec=%s" % (
    mode, tasks.score_j1(obj, r), r["reasoning_tokens_exact"], r["reasoning_sec"]))
print("raw:", (r["content_text"] or "")[:160].replace("\n", " "))

# j2 grammar
r = llm.call(M, tasks.JSON_TASKS["j2"]["prompt"], temperature=0.7,
             schema=tasks.JSON_TASKS["j2"]["schema"], schema_name="j2", abort_sec=300)
obj, mode = llm.parse_json(r["content_text"])
print("\nj2 grammar mode=%s score=%s" % (mode, {k: v for k, v in tasks.score_j2(obj, r).items() if k != "detail"}))

# f1 copy
r = llm.call(M, tasks.AXES["f1_copy"]["prompt"], temperature=0.7, abort_sec=300)
obj, mode = llm.parse_json(r["content_text"])
print("\nf1 copy", mode, tasks.score_f1(obj, r))

# f8 tool
r = llm.call(M, tasks.F8_ITEMS[1][0], temperature=0.7, abort_sec=240,
             extra={"tools": tasks.TOOLS, "tool_choice": "auto"})
print("\nf8 tools calls=%s score=%s" % (r["tool_calls"], axes_probe.score_f8_expected(r, 1)))

# write short (nothink)
brief = llm.brief_text()
r = llm.call(M, brief + tasks.SHORT_TASK, temperature=0.7, abort_sec=300,
             extra={"chat_template_kwargs": {"enable_thinking": False}})
print("\nshort nothink tokens=%s sec=%s text=%s" % (
    r["content_tokens_exact"], r["total_sec"], (r["content_text"] or "")[:120].replace("\n", " ")))
print("\nTOK_FAIL", llm.TOK_FAIL)
