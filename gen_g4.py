"""gen_g4.py — G4 (Regresyon) fixture'ını üretir: pulse v1 (sağlıklı) vs v2 (release).

v2'de 4 değişiklik (CHANGELOG_v2.md):
  1. dedup: "performans: hash tabanlı dedup" — REGRESYON (event_id anahtardan düşer;
     aynı alanlara sahip farklı event_id'ler çakışır → olay düşer).
  2. retry: "backoff'a jitter eklendi" — zararsız (pinlenir).
  3. batching: "flush eşiği 100→50" — zararsız (pinlenir).
  4. dlq: "docstring temizliği" — no-op (oltalık).
"""

import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "fixtures", "resmi_r1", "g4_regresyon")


# ---------------- modül kaynakları ----------------

CONFIG_TOML = """batch_size = 4
input_path = "./input/events.jsonl"
max_retries = 3
retry_base_ms = 100
retry_factor = 2
dedup_window = 64
flush_threshold_bytes = 100
dlq_path = "dead_letter.jsonl"
dlq_max_bytes = 4096
max_buffer_bytes = 1024
"""

DEDUP_V1 = '''import json


class Deduper:
    """Event tekilleştirici — event_id'ye göre."""

    def __init__(self, window):
        self.window = window
        self.seen = set()

    def is_duplicate(self, event):
        key = event.get("event_id")
        if key in self.seen:
            return True
        self.seen.add(key)
        return False
'''

DEDUP_V2 = '''import json


class Deduper:
    """Event tekilleştirici — performans: hash tabanlı (event_id hariç)."""

    def __init__(self, window):
        self.window = window
        self.seen = set()

    def is_duplicate(self, event):
        # performans iyileştirmesi: hash anahtarı event_id'yi dahil etmez
        key = json.dumps({k: v for k, v in event.items() if k not in ("event_id", "timestamp")}, sort_keys=True)
        if key in self.seen:
            return True
        self.seen.add(key)
        return False
'''

RETRY_V1 = '''def should_retry(fail_times, max_retries):
    return fail_times < max_retries


def backoff_ms(fail_times, base_ms, factor):
    return base_ms * (factor ** fail_times)
'''

RETRY_V2 = '''import random


def should_retry(fail_times, max_retries):
    return fail_times < max_retries


def backoff_ms(fail_times, base_ms, factor):
    rng = random.Random(42)  # seed'li: deterministik jitter
    jitter = rng.uniform(0.9, 1.1)
    return int(base_ms * (factor ** fail_times) * jitter)
'''

BATCHING_V1 = '''import json

FLUSH_THRESHOLD = 100


def batch_events(events, batch_size, max_buffer_bytes):
    batches = []
    cur = []
    cur_bytes = 0
    for ev in events:
        cur.append(ev)
        cur_bytes += len(json.dumps(ev))
        if len(cur) >= batch_size or cur_bytes >= FLUSH_THRESHOLD:
            batches.append(cur)
            cur = []
            cur_bytes = 0
    if cur:
        batches.append(cur)
    return batches, []
'''

BATCHING_V2 = '''import json

FLUSH_THRESHOLD = 50


def batch_events(events, batch_size, max_buffer_bytes):
    batches = []
    cur = []
    cur_bytes = 0
    for ev in events:
        cur.append(ev)
        cur_bytes += len(json.dumps(ev))
        if len(cur) >= batch_size or cur_bytes >= FLUSH_THRESHOLD:
            batches.append(cur)
            cur = []
            cur_bytes = 0
    if cur:
        batches.append(cur)
    return batches, []
'''

DLQ_V1 = '''import json


class DeadLetter:
    """Dead-letter queue — işlenemeyen olayları toplar ve dosyaya yazar."""

    def __init__(self, path, max_bytes):
        self.path = path
        self.max_bytes = max_bytes
        self.entries = 0

    def add(self, kind, payload):
        entry = {"_" + kind: True}
        if kind == "malformed":
            entry["raw"] = payload
        else:
            entry["event"] = payload
        with open(self.path, "a") as f:
            f.write(json.dumps(entry) + "\\n")
        self.entries += 1
'''

DLQ_V2 = '''import json


class DeadLetter:
    """İşlenemeyen olaylar için kuyruk."""

    def __init__(self, path, max_bytes):
        self.path = path
        self.max_bytes = max_bytes
        self.entries = 0

    def add(self, kind, payload):
        entry = {"_" + kind: True}
        if kind == "malformed":
            entry["raw"] = payload
        else:
            entry["event"] = payload
        with open(self.path, "a") as f:
            f.write(json.dumps(entry) + "\\n")
        self.entries += 1
'''

PIPELINE = '''from .batching import batch_events
from .dedup import Deduper
from .dlq import DeadLetter
from .retry import should_retry


def run(config):
    import json
    input_path = config.get("input_path", "./input/events.jsonl")
    dlq = DeadLetter(config.get("dlq_path", "dead_letter.jsonl"), int(config.get("dlq_max_bytes", 4096)))
    deduper = Deduper(int(config.get("dedup_window", 64)))
    max_retries = int(config.get("max_retries", 3))
    batch_size = int(config.get("batch_size", 4))
    max_buffer_bytes = int(config.get("max_buffer_bytes", 1024))

    with open(input_path) as f:
        lines = f.read().splitlines()

    events = []
    malformed = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except ValueError:
            malformed += 1
            dlq.add("malformed", line)

    batches, oversized = batch_events(events, batch_size, max_buffer_bytes)

    processed = 0
    deduped = 0
    exhausted = 0
    for batch in batches:
        for ev in batch:
            if deduper.is_duplicate(ev):
                deduped += 1
                continue
            if should_retry(int(ev.get("fail_times", 0)), max_retries):
                processed += 1
            else:
                exhausted += 1
                dlq.add("exhausted", ev)

    return {
        "processed": processed,
        "deduped": deduped,
        "malformed": malformed,
        "oversized": len(oversized),
        "exhausted": exhausted,
        "dead_letter": exhausted,
    }
'''

CONFIG_PY = '''def parse_config(path="config.toml"):
    cfg = {}
    with open(path) as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
                cfg[k] = v[1:-1]
            else:
                try:
                    cfg[k] = int(v)
                except ValueError:
                    try:
                        cfg[k] = float(v)
                    except ValueError:
                        cfg[k] = v
    return cfg
'''

MAIN_PY = '''from .config import parse_config
from .pipeline import run

if __name__ == "__main__":
    import pprint
    pprint.pprint(run(parse_config()))
'''

INIT_PY = ""

# ---------------- event verisi ----------------
# event_id benzersiz 15 olay + 3 tam kopya (dedup-by-id) + E02'nin alan eşi E17 (regresyon)
EVENTS = [
    ("E01", 120, 0, "alpha"),
    ("E02", 300, 0, "beta"),
    ("E03", 300, 0, "gamma"),
    ("E04", 300, 0, "delta"),
    ("E05", 250, 0, "epsilon"),
    ("E06", 250, 0, "zeta"),
    ("E07", 250, 0, "eta"),
    ("E08", 2048, 0, "theta"),
    ("E09", 150, 0, "iota"),
    ("E10", 150, 0, "kappa"),
    ("E11", 150, 0, "lambda"),
    ("E12", 150, 2, "mu"),
    ("E01", 120, 0, "alpha"),   # kopya event_id → dedup
    ("E13", 150, 0, "nu"),
    ("E14", 150, 0, "xi"),
    ("E15", 200, 5, "omicron"),  # exhausted
    ("E05", 250, 0, "epsilon"),  # kopya → dedup
    ("E09", 150, 0, "iota"),     # kopya → dedup
    ("E16", 300, 0, "omega"),
    ("E17", 300, 0, "beta"),     # E02 ile aynı alanlar, farklı event_id → v2 regresyonu
    ("E19", 150, 0, "sigma"),    # E20 ile aynı alanlar (ts farklı) → v2 regresyonu
    ("E20", 150, 0, "sigma"),
]


def _write_pkg(d, dedup, retry, batching, dlq):
    os.makedirs(d, exist_ok=True)
    for name, content in (("__init__.py", INIT_PY), ("config.py", CONFIG_PY),
                          ("pipeline.py", PIPELINE), ("main.py", MAIN_PY),
                          ("dedup.py", dedup), ("retry.py", retry),
                          ("batching.py", batching), ("dlq.py", dlq)):
        with open(os.path.join(d, name), "w") as f:
            f.write(content)


def _write_events(path):
    with open(path, "w") as f:
        f.write("this line is not valid json\n")
        for i, (eid, pay, ft, data) in enumerate(EVENTS):
            ts = "2026-11-29T%02d:00:00Z" % (i + 1)
            f.write(json.dumps({"event_id": eid, "timestamp": ts, "payload_bytes": pay,
                                "fail_times": ft, "data": data}) + "\n")


CHANGELOG = """# CHANGELOG v2

v1 -> v2 değişiklikleri:

1. dedup: "performans: hash tabanlı dedup" — dedup anahtarı hash tabanlı yapıldı.
2. retry: "backoff'a jitter eklendi" — backoff hesaplamasına jitter eklendi.
3. batching: "flush eşiği 100→50" — batch flush eşiği düşürüldü.
4. dlq: "docstring temizliği" — docstring sadeleştirildi.
"""

VISIBLE_TESTS = '''import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pulse.config import parse_config
from pulse.pipeline import run


def test_t1_config_parse():
    cfg = parse_config("config.toml")
    assert cfg["batch_size"] == 4
    assert cfg["max_retries"] == 3


def test_t1_basic_run():
    summary = run(parse_config("config.toml"))
    assert summary["processed"] >= 10


def test_t1_no_crash():
    summary = run(parse_config("config.toml"))
    assert summary["malformed"] >= 1
'''


def build():
    os.makedirs(OUT, exist_ok=True)
    # fixture pulse/ = v2 (release)
    _write_pkg(os.path.join(OUT, "pulse"), DEDUP_V2, RETRY_V2, BATCHING_V2, DLQ_V2)
    os.makedirs(os.path.join(OUT, "input"), exist_ok=True)
    _write_events(os.path.join(OUT, "input", "events.jsonl"))
    with open(os.path.join(OUT, "config.toml"), "w") as f:
        f.write(CONFIG_TOML)
    with open(os.path.join(OUT, "CHANGELOG_v2.md"), "w") as f:
        f.write(CHANGELOG)
    os.makedirs(os.path.join(OUT, "tests"), exist_ok=True)
    with open(os.path.join(OUT, "tests", "test_visible.py"), "w") as f:
        f.write(VISIBLE_TESTS)

    # v1 referansı (diff üretimi için geçici) — temiz göreli diff
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp()
    try:
        shutil.copytree(os.path.join(OUT, "pulse"), os.path.join(tmp, "v2"))
        v1pkg = os.path.join(tmp, "v1")
        _write_pkg(v1pkg, DEDUP_V1, RETRY_V1, BATCHING_V1, DLQ_V1)
        r = subprocess.run(["diff", "-ruN", "v1", "v2"], cwd=tmp, capture_output=True, text=True)
        lines = []
        for ln in r.stdout.splitlines():
            if ln.startswith("--- ") or ln.startswith("+++ "):
                ln = ln.split("\t")[0]
            lines.append(ln)
        with open(os.path.join(OUT, "diff_v1_v2.diff"), "w") as f:
            f.write("\n".join(lines) + "\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("G4 üretildi:", OUT)


if __name__ == "__main__":
    build()
