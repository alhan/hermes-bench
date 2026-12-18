#!/usr/bin/env python3
"""Faz 2 — birinci kosudaki olculemeyen hucreleri kapatir.

Neden gerekli (26 Kas, kosu 20261126 sonrasi):
  * j5/f5 (45.6k baglam, 12 alan): Q2/Q4 dusunmeyi bitirip icerik uretmedi (900 s abort, ~28k reasoning token).
    -> think kolu 1800 s ile, nothink kolu ayri olculur.
  * f4 (3000 kelime): uc modelde de ayni kader; hedef 1200 kelimeye cekildi, nothink kol.
  * Q8 248k: 30 satir "upstream disconnection" ile bozuldu (sunucu dibi); retry'li yeniden kosu.
  * yazma JSON son-satir kontrolu hataliydi (govdedeki suslu parantez) -> fixup.py rescore ile duzeltildi.

Kullanim: python3 phase2.py --run results/20261126 [--models Q2,Q4,Q8] [--dry]
"""
import argparse
import json
import os

import llm
import tasks

HERE = os.path.dirname(os.path.abspath(__file__))
IDS = {"Q2": "Qwen38-UD-Q2-KXL-nomtp-262k", "Q4": "Qwen38-UD-Q4-KXL-nomtp-262k",
       "Q8": "Qwen38-UD-Q8-KXL-nomtp-248k"}
SUPERSEDE = {"j5_free", "f4_length_1", "f4_length_2", "f4_length_3", "f4_length_4",
             "f5_ctx_1", "f5_ctx_2", "f5_ctx_3", "f5_ctx_4", "f5_ctx_5", "f5_ctx_6"}


def slug(m):
    return m.lower().replace("-", "_").replace(".", "_")


def supersede(run_dir):
    """Olculemeyen hucreleri .superseded.jsonl'a tasi (kayit korunur, resume yeniden kosar)."""
    n = 0
    for f in [os.path.join(run_dir, d, p) for d in os.listdir(run_dir)
              if os.path.isdir(os.path.join(run_dir, d)) for p in ("json.jsonl", "axes.jsonl")]:
        if not os.path.exists(f):
            continue
        keep, out = [], []
        for line in open(f, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            bad = str(r.get("finish")) in ("None", "null") or str(r.get("finish")).startswith("error")
            if r.get("task") in SUPERSEDE or bad:
                out.append(line)
            else:
                keep.append(line)
        if out:
            open(f.replace(".jsonl", ".superseded.jsonl"), "a", encoding="utf-8").write("\n".join(out) + "\n")
            open(f, "w", encoding="utf-8").write(("\n".join(keep) + "\n") if keep else "")
            n += len(out)
            print("  %s: %d satir superseded" % (os.path.basename(os.path.dirname(f)), len(out)), flush=True)
    print("supersede toplam:", n, flush=True)


def run_cell(model, path, phase, task, arm, rep, prompt, mode, abort, score_fn, schema=None):
    if ("%s_%s" % (task, arm), str(rep)) in {(k[1], k[2]) for k in llm.done_keys(path)}:
        return
    extra = {"chat_template_kwargs": {"enable_thinking": mode == "think"}}
    r = llm.call_retry(model, prompt, temperature=0.7, schema=schema, abort_sec=abort, extra=extra)
    obj, jmode = llm.parse_json(r["content_text"])
    sc = score_fn(obj, r) if score_fn else {}
    row = {"phase": phase, "task": "%s_%s" % (task, arm), "arm": arm, "repeat": rep, "model": model,
           "json_task": task, "axis": task, "json_mode": jmode, "json_strict": jmode == "strict",
           "json_ok": jmode in ("strict", "tail", "tail_array"), "json": obj,
           **{k: r[k] for k in r if k not in ("reasoning_text", "content_text", "usage", "logprobs")}, **sc}
    llm.append_jsonl(path, row)
    print(json.dumps({"model": model[-12:], "task": row["task"], "rep": rep, "mode": mode, "rtok": r["reasoning_tokens_exact"],
                      "rsec": r["reasoning_sec"], "ctok": r["content_tokens_exact"], "sec": r["total_sec"],
                      "finish": r["finish"], "attempts": r.get("attempt"), "ok": sc.get("ok"),
                      "fields": sc.get("n_fields")}, ensure_ascii=False), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=os.path.join(HERE, "results", "20261126"))
    ap.add_argument("--models", default="Q2,Q4,Q8")
    ap.add_argument("--legs", default="cheap,refill,think")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    legs = [x.strip() for x in a.legs.split(",") if x.strip()]
    print("== supersede ==", flush=True)
    if not a.dry:
        supersede(a.run)
    keys = [x.strip() for x in a.models.split(",") if x.strip()]

    if "cheap" in legs:
        for key in keys:
            m, d = IDS[key], os.path.join(a.run, slug(IDS[key]))
            os.makedirs(d, exist_ok=True)
            apth = os.path.join(d, "axes.jsonl")
            print("== %s: f5 nothink + f4 nothink ==" % key, flush=True)
            for rep in (1, 2, 3):
                run_cell(m, apth, "axes", "f5_ctx", "nothink", rep, tasks.AXES["f5_ctx"]["prompt"], "nothink",
                         600, tasks.score_f5)
            for rep in (1, 2, 3, 4):
                run_cell(m, apth, "axes", "f4_length", "nothink", rep, tasks.F4_PROMPT, "nothink", 900,
                         tasks.score_f4)

    if "refill" in legs:
        for key in keys:
            if key not in ("Q8", "Q4"):
                continue
            m = IDS[key]
            d = os.path.join(a.run, slug(m))
            jp, apth = os.path.join(d, "json.jsonl"), os.path.join(d, "axes.jsonl")
            print("== %s: kopmus JSON satirlari (retry) ==" % key, flush=True)
            for tid, t in tasks.JSON_TASKS.items():
                if tid == "j5":
                    continue
                n = 4 if tid == "j4" else 6
                for rep in range(1, n + 1):
                    run_cell(m, jp, "json", tid, "free", rep, t["prompt"], "think", 900, t["score"])
                    if tid in ("j2", "j4", "j7"):
                        run_cell(m, jp, "json", tid, "grammar", rep, t["prompt"], "think", 900, t["score"],
                                 schema=t["schema"])
            print("== %s: kopmus eksen satirlari (retry) ==" % key, flush=True)
            import axes_probe
            for tid, t in tasks.AXES.items():
                if tid in ("f5_ctx", "f4_length"):
                    continue
                for rep in range(1, {"f1_copy": 6, "f2_math": 6, "f7_stab": 10, "f8_tools": 8}[tid] + 1):
                    if tid == "f8_tools":
                        if ("%s_free" % tid, str(rep)) in {(k[1], k[2]) for k in llm.done_keys(apth)}:
                            continue
                        idx = (rep - 1) % len(tasks.F8_ITEMS)
                        r = llm.call_retry(m, tasks.F8_ITEMS[idx][0], temperature=0.7, abort_sec=240,
                                           extra={"tools": tasks.TOOLS, "tool_choice": "auto",
                                                  "chat_template_kwargs": {"enable_thinking": True}})
                        sc = axes_probe.score_f8_expected(r, idx)
                        llm.append_jsonl(apth, {"phase": "axes", "task": "%s_free" % tid, "arm": "free",
                                                "repeat": rep, "model": m, "axis": tid,
                                                **{k: r[k] for k in r if k not in ("reasoning_text", "content_text", "usage", "logprobs")},
                                                **sc})
                    else:
                        run_cell(m, apth, "axes", tid, "free", rep, t["prompt"], "think", 900, t["score"])

    if "think" in legs:
        for key in keys:
            m, d = IDS[key], os.path.join(a.run, slug(IDS[key]))
            os.makedirs(d, exist_ok=True)
            jp = os.path.join(d, "json.jsonl")
            print("== %s: j5 think 1800s ==" % key, flush=True)
            for rep in (1, 2):
                run_cell(m, jp, "json", "j5", "think", rep, tasks.JSON_TASKS["j5"]["prompt"], "think", 1800,
                         tasks.score_j5)


if __name__ == "__main__":
    main()
