from .batching import batch_events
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
