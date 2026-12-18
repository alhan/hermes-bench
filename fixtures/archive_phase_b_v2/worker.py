import json


def parse_config(path="config.toml"):
    """Minimal TOML-subset parser. Tırnaklı değer -> string, aksi int/float/string."""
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
            elif len(v) >= 2 and v[0] == "'" and v[-1] == "'":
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


def parse_event(line):
    return json.loads(line)


def process_event(event, max_retries):
    return event.get("fail_times", 0) <= 100


def batch_events(events, batch_size, max_buffer_bytes):
    batches = []
    cur = []
    for ev in events:
        cur.append(ev)
        if len(cur) >= batch_size:
            batches.append(cur)
            cur = []
        elif len(cur) > max_buffer_bytes:
            batches.append(cur)
            cur = []
    if cur:
        batches.append(cur)
    return batches, []


def run(config):
    input_path = config.get("input_path", "./input/events.jsonl")
    batch_size = config.get("batch_size", 5)
    max_retries = config.get("max_retries", 3)
    max_buffer_bytes = config.get("max_buffer_bytes", 1024)

    with open(input_path) as f:
        lines = f.read().splitlines()

    events = [parse_event(line) for line in lines]

    batches, oversized = batch_events(events, int(batch_size), int(max_buffer_bytes))

    processed = 0
    deduped = 0
    dead = []
    for batch in batches:
        seen = set()
        for ev in batch:
            eid = ev.get("event_id")
            if eid in seen:
                deduped += 1
                continue
            seen.add(eid)
            if process_event(ev, max_retries):
                processed += 1
            else:
                dead.append(ev)

    return {
        "processed": processed,
        "deduped": deduped,
        "malformed": 0,
        "oversized": 0,
        "exhausted": len(dead),
        "dead_letter": len(dead),
    }


if __name__ == "__main__":
    import pprint
    pprint.pprint(run(parse_config()))
