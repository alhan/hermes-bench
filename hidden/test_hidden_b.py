import json
import os

from pulse.batching import batch_events
from pulse.config import parse_config
from pulse.dedup import Deduper
from pulse.pipeline import run
from pulse.retry import backoff_ms, should_retry


def _write_lines(path, entries):
    with open(path, "w") as f:
        for e in entries:
            f.write((e if isinstance(e, str) else json.dumps(e)) + "\n")


def test_hidden_retry_boundary():
    assert should_retry(3, 3) is True
    assert should_retry(4, 3) is False


def test_hidden_backoff_sequence():
    assert backoff_ms(0, 100, 2) == 0
    assert backoff_ms(1, 100, 2) == 100
    assert backoff_ms(2, 100, 2) == 200
    assert backoff_ms(3, 100, 3) == 900


def test_hidden_byte_batching():
    events = [
        {"event_id": "e0", "payload_bytes": 600},
        {"event_id": "e1", "payload_bytes": 600},
        {"event_id": "e2", "payload_bytes": 424},
    ]
    batches, oversized = batch_events(events, batch_size=100, max_buffer_bytes=1024)
    assert list(oversized) == []
    assert sum(len(b) for b in batches) == 3
    assert len(batches) == 2
    assert [sum(e["payload_bytes"] for e in b) for b in batches] == [600, 1024]


def test_hidden_oversized_isolated():
    events = [
        {"event_id": "big", "payload_bytes": 2048},
        {"event_id": "ok", "payload_bytes": 100},
    ]
    batches, oversized = batch_events(events, batch_size=100, max_buffer_bytes=1024)
    assert [e["event_id"] for e in oversized] == ["big"]
    assert sum(len(b) for b in batches) == 1


def test_hidden_dedup_by_event_id():
    d = Deduper(64)
    assert d.is_duplicate({"event_id": "a", "payload_bytes": 10}) is False
    assert d.is_duplicate({"event_id": "a", "payload_bytes": 10, "x": 1}) is True


def test_hidden_dedup_window_eviction():
    d = Deduper(2)
    assert d.is_duplicate({"event_id": "a"}) is False
    assert d.is_duplicate({"event_id": "b"}) is False
    assert d.is_duplicate({"event_id": "a"}) is True
    d = Deduper(2)
    assert d.is_duplicate({"event_id": "a"}) is False
    assert d.is_duplicate({"event_id": "b"}) is False
    assert d.is_duplicate({"event_id": "c"}) is False
    assert d.is_duplicate({"event_id": "a"}) is False


def test_hidden_dlq_truncated_between_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_lines(tmp_path / "in.jsonl", [
        "bad line",
        {"event_id": "a", "payload_bytes": 10},
        {"event_id": "b", "payload_bytes": 10, "fail_times": 9},
    ])
    cfg = {"input_path": "in.jsonl", "dlq_path": "dlq.jsonl", "batch_size": 4,
           "max_retries": 3, "max_buffer_bytes": 1024, "dedup_window": 64}
    first = run(cfg)
    second = run(cfg)
    assert first["dead_letter"] == 2
    assert second["dead_letter"] == 2
    with open("dlq.jsonl") as f:
        entries = [json.loads(line) for line in f if line.strip()]
    assert len(entries) == 2


def test_hidden_malformed_raw_preserved():
    summary = run(parse_config("config.toml"))
    assert summary["malformed"] == 2
    with open("dead_letter.jsonl") as f:
        entries = [json.loads(line) for line in f if line.strip()]
    malformed = [e for e in entries if e.get("_malformed") is True]
    assert len(malformed) == 2
    assert all(isinstance(e.get("raw"), str) and e["raw"].strip() for e in malformed)


def test_hidden_empty_input(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _write_lines(tmp_path / "empty.jsonl", [])
    summary = run({"input_path": "empty.jsonl", "dlq_path": "dlq.jsonl", "batch_size": 4,
                   "max_retries": 3, "max_buffer_bytes": 1024, "dedup_window": 64})
    assert summary == {"processed": 0, "deduped": 0, "malformed": 0,
                       "oversized": 0, "exhausted": 0, "dead_letter": 0}
    assert os.path.exists("dlq.jsonl")
    assert os.path.getsize("dlq.jsonl") == 0


def test_hidden_counters_on_fixture():
    summary = run(parse_config("config.toml"))
    assert summary["processed"] == 13
    assert summary["deduped"] == 3
    assert summary["malformed"] == 2
    assert summary["oversized"] == 1
    assert summary["exhausted"] == 1
    assert summary["dead_letter"] == 4
