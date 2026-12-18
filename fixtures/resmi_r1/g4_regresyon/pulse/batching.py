import json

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
