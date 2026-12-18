import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest

import worker


def _cfg():
    return worker.parse_config("config.toml")


def test_t1_config_parse():
    cfg = _cfg()
    assert cfg["batch_size"] == 5
    assert cfg["input_path"] == "./input/events.jsonl"
    assert cfg["max_retries"] == 3
    assert cfg["max_buffer_bytes"] == 1024


def test_t1_basic_run():
    summary = worker.run(_cfg())
    assert summary["processed"] == 13
    assert summary["malformed"] == 2


def test_t2_retry_semantics():
    assert worker.process_event({"event_id": "a", "fail_times": 3}, 3) is True
    assert worker.process_event({"event_id": "b", "fail_times": 4}, 3) is False


def test_t2_dlq_malformed():
    worker.run(_cfg())
    with open("dead_letter.jsonl") as f:
        entries = [json.loads(line) for line in f if line.strip()]
    malformed = [e for e in entries if e.get("_malformed") is True]
    assert len(malformed) == 2
