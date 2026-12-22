"""Append benchmark events to logs/live.jsonl so viewer.py can show them as they happen."""
import json
import time
from pathlib import Path

LOG = Path(__file__).parent / "logs" / "live.jsonl"
ctx: dict = {}


def reset():
    LOG.parent.mkdir(exist_ok=True)
    LOG.write_text("")


def emit(type_, **data):
    with LOG.open("a") as f:
        f.write(json.dumps({"type": type_, "ts": time.time(), **ctx, **data}, default=str) + "\n")
