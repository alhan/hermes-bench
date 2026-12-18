def batch_events(events, batch_size, max_buffer_bytes):
    batches = []
    cur = []
    for ev in events:
        cur.append(ev)
        if len(cur) >= batch_size:
            batches.append(cur)
            cur = []
    if cur:
        batches.append(cur)
    return batches, []
