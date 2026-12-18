import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pulse.config import parse_config
from pulse.pipeline import run


def test_t1_config_parse():
    cfg = parse_config("config.toml")
    assert cfg["batch_size"] == 4
    assert cfg["input_path"] == "./input/events.jsonl"
    assert cfg["max_retries"] == 3
    assert cfg["max_buffer_bytes"] == 1024


def test_t1_basic_run():
    summary = run(parse_config("config.toml"))
    assert summary["processed"] == 13


def test_t1_counts_dedup():
    summary = run(parse_config("config.toml"))
    assert summary["deduped"] == 3
