#!/usr/bin/env python3
"""P1b — KLD yerine istemci tarafi proxy: greedy pozisyon uyumu + token logprob.

llama-perplexity bu buildde segfault verdigi icin (build 1431) mekanik sinyal
sunucu tarafinda alinamiyor; ayni promptta greedy cozumleme karsilastirilir.
"""
import argparse
import json
import math
import os
import statistics as st

import llm

PROMPTS = [
    "Su soruyu tek cumleyle yanitla: maskeleme kurali hangi revizyonla degisti?",
    "Asagidaki metni tek paragrafta Turkce ozetle: gecikme butcesi 45 ms, mevcut deger 22 ms, marj 23 ms.",
    "Su 3 sayiyi topla ve sadece sonucu yaz: 187, 96, 241.",
    "Tek cumle: veri boru hattinda PII maskeleme neden zorunlu?",
    "Su cumleyi tamamla: Olcumler gosteriyor ki quantizasyon ...",
    "Bir JSON nesnesi uret: {\"revizyon\": str, \"marj_ms\": int}. Sadece JSON.",
    "Ingilizce tek cumle: what is the main trade-off of running a 27B model at Q2?",
    "Su listeyi virgulle birlestir ve tek satir yaz: sensor-a, sensor-b, sensor-c.",
]


def model_slug(m):
    return m.lower().replace("-", "_").replace(".", "_")


def run(model, out_dir):
    path = os.path.join(out_dir, model_slug(model), "logprob.jsonl")
    for i, p in enumerate(PROMPTS, 1):
        if ("logprob", str(i), str(1), "free") in llm.done_keys(path):
            continue
        r = llm.call(model, p, temperature=0.0, abort_sec=300, want_logprobs=5,
                     extra={"chat_template_kwargs": {"enable_thinking": False}})
        lps = [x for x in (r.get("logprobs") or []) if x.get("lp") is not None]
        toks = [x.get("t") or "" for x in lps]
        mean_lp = round(st.mean([x["lp"] for x in lps]), 4) if lps else None
        row = {"phase": "logprob", "task": "lp_%02d" % i, "repeat": 1, "arm": "free", "model": model,
               "prompt": p, "tokens": toks, "mean_logprob": mean_lp, "n_tokens": len(toks),
               "perplexity_proxy": round(math.exp(-mean_lp), 3) if mean_lp is not None else None,
               **{k: r[k] for k in r if k not in ("reasoning_text", "content_text", "usage", "logprobs")}}
        llm.append_jsonl(path, row)
        print(json.dumps({"task": row["task"], "model": model, "mean_logprob": mean_lp,
                          "n": len(toks), "finish": row["finish"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    for m in [x.strip() for x in a.models.split(",") if x.strip()]:
        run(m, a.out)
