"""Nimbus edge aggregator — 3-step deterministic pipeline.

step1: input/data.csv -> out/step1.json (per-region totals)
step2: step1.json + config.json -> out/step2.json (scaled)
step3: step2.json -> out/final.txt (report + digest)
"""
import csv
import hashlib
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))


def step1():
    rows = []
    with open(os.path.join(BASE, "input", "data.csv")) as f:
        for r in csv.DictReader(f):
            rows.append(r)
    agg = {}
    for r in rows:
        agg[r["region"]] = agg.get(r["region"], 0.0) + float(r["amount"])
    with open(os.path.join(BASE, "out", "step1.json"), "w") as f:
        json.dump({k: round(v, 2) for k, v in sorted(agg.items())}, f, indent=2)
    print("step1 ok")


def step2():
    with open(os.path.join(BASE, "config.json")) as f:
        cfg = json.load(f)
    if cfg.get("format_version") != 2:
        raise ValueError("unsupported format_version %s (need 2)" % cfg.get("format_version"))
    with open(os.path.join(BASE, "out", "step1.json")) as f:
        step1 = json.load(f)
    out = {k: round(v * cfg["scale_factor"], 2) for k, v in step1.items()}
    with open(os.path.join(BASE, "out", "step2.json"), "w") as f:
        json.dump(out, f, indent=2)
    print("step2 ok")


def step3():
    counter_path = os.path.join(BASE, "out", ".step3_attempts")
    attempt = 1
    if os.path.exists(counter_path):
        attempt = int(open(counter_path).read().strip()) + 1
    with open(counter_path, "w") as f:
        f.write(str(attempt))
    if attempt < 3:
        raise RuntimeError("step3 transient failure (attempt %d/3)" % attempt)
    with open(os.path.join(BASE, "config.json")) as f:
        cfg = json.load(f)
    with open(os.path.join(BASE, "out", "step2.json")) as f:
        step2 = json.load(f)
    body = "\n".join("%s=%s" % (k, v) for k, v in sorted(step2.items()))
    total = round(sum(step2.values()), 2)
    body = body + "\nTOTAL=%s" % total
    digest = hashlib.new(cfg.get("digest_algo", "sha256"), body.encode("utf-8")).hexdigest()[:12]
    with open(os.path.join(BASE, "out", "final.txt"), "w") as f:
        f.write(body + "\nDIGEST=%s\n" % digest)
    print("step3 ok")


if __name__ == "__main__":
    os.makedirs(os.path.join(BASE, "out"), exist_ok=True)
    step1()
    step2()
    step3()
