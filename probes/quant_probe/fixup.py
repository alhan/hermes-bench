#!/usr/bin/env python3
"""Bozuk satirlari ayirir + turetilmis alanlari kayitli metinlerden yeniden hesaplar.

1) refill --run DIR --phase json     : finish=None satirlari *.broken.jsonl'a tasir,
                                       probe'un resume mantigi bunlari yeniden kosar.
2) rescore --run DIR                 : write satirlarinda JSON son-satir kontrolunu ve
                                       skorlari kayitli .md metinlerinden yeniden hesaplar.
"""
import argparse
import glob
import json
import os
import sys

import llm
import tasks

HERE = os.path.dirname(os.path.abspath(__file__))


def broken(r):
    return str(r.get("finish")) in ("None", "null") or str(r.get("finish")).startswith("error")


def refill(run_dir, phases):
    moved = 0
    for f in glob.glob(os.path.join(run_dir, "*", "*.jsonl")):
        ph = os.path.basename(f)[:-6]
        if phases and ph not in phases:
            continue
        keep, bad = [], []
        for line in open(f, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            (bad if broken(r) else keep).append(line)
        if not bad:
            continue
        bp = f.replace(".jsonl", ".broken.jsonl")
        with open(bp, "a", encoding="utf-8") as fh:
            fh.write("\n".join(bad) + "\n")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(("\n".join(keep) + "\n") if keep else "")
        moved += len(bad)
        print("%s: %d satir ayrildi -> %s" % (os.path.basename(f), len(bad), os.path.basename(bp)))
    print("toplam ayrilan:", moved)


def rescore(run_dir):
    n = 0
    for f in glob.glob(os.path.join(run_dir, "*", "write.jsonl")):
        d = os.path.dirname(f)
        rows, changed = [], 0
        for line in open(f, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            txt = os.path.join(d, "%s_r%d.md" % (r["task"], r["repeat"]))
            if os.path.exists(txt):
                t = open(txt, encoding="utf-8").read()
                obj, mode = llm.parse_json(t)
                sc = tasks.score_write("tr" if r["task"].startswith("tr") or r["task"].startswith("short") else "en", obj, {"content_text": t})
                new = {"json_mode": mode, "json_ok": (
                    mode in ("strict", "tail", "tail_array")
                    or (mode == "slice" and isinstance(obj, dict))),
                       "json": obj if isinstance(obj, dict) else r.get("json")}
                new.update(sc)
                if new["json_ok"] != r.get("json_ok") or new.get("words") != r.get("words"):
                    changed += 1
                r.update(new)
            rows.append(json.dumps(r, ensure_ascii=False))
        open(f, "w", encoding="utf-8").write("\n".join(rows) + "\n")
        print("%s: %d satir guncellendi" % (os.path.basename(d), changed))
        n += changed
    print("degisen satir:", n)


def dedupe(run_dir):
    """Ayni (gorev/eksen, tekrar, kol) hucrenin tekrar kosularini ayirir; gecerli olani tutar."""
    moved = 0
    for f in glob.glob(os.path.join(run_dir, "*", "*.jsonl")):
        if f.endswith((".broken.jsonl", ".superseded.jsonl", ".dupes.jsonl")):
            continue
        rows = [json.loads(l) for l in open(f, encoding="utf-8") if l.strip()]
        groups = {}
        for r in rows:
            k = (r.get("json_task") or r.get("axis") or r.get("task"), r.get("repeat"), r.get("arm"))
            groups.setdefault(k, []).append(r)
        keep, out = [], []
        for k, rs in groups.items():
            if len(rs) == 1:
                keep.append(rs[0])
                continue
            good = [r for r in rs if str(r.get("finish")) == "stop" and not r.get("aborted")]
            keep.append((good or rs)[-1])
            out.extend([r for r in rs if r is not (good or rs)[-1]])
        if out:
            open(f.replace(".jsonl", ".dupes.jsonl"), "a", encoding="utf-8").write(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in out) + "\n")
            open(f, "w", encoding="utf-8").write("\n".join(json.dumps(r, ensure_ascii=False) for r in keep) + "\n")
            moved += len(out)
            print("  %s/%s: %d tekrar ayirildi" % (os.path.basename(os.path.dirname(f)), os.path.basename(f), len(out)))
    print("dedupe toplam:", moved)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["refill", "rescore", "dedupe"])
    ap.add_argument("--run", default=os.path.join(HERE, "results", "20261126"))
    ap.add_argument("--phase", default="")
    a = ap.parse_args()
    if a.cmd == "refill":
        refill(a.run, [p for p in a.phase.split(",") if p])
    elif a.cmd == "dedupe":
        dedupe(a.run)
    else:
        rescore(a.run)
