"""Needle 3 (Cactus Compute) backend: runs in-process, not through Ollama.

Two scored variants come out of one pass over the dataset:
  needle3       the calls the engine returns (its own confidence/validation gate applied)
  needle3-raw   the model's best guess, including calls the engine suppressed
"""
import json
import os
import time

os.environ.setdefault("CACTUS_TELEMETRY", "0")
os.environ.setdefault("DO_NOT_TRACK", "1")


class Needle:
    def __init__(self, tools, weights=None):
        import cactus
        t0 = time.perf_counter()
        self.agent = cactus.Cactus(tools=tools, stateless=True, auto_date=False, weights=weights)
        self.agent.complete("Hello")  # warm-up
        self.load_ms = (time.perf_counter() - t0) * 1000

    def call(self, text):
        t0 = time.perf_counter()
        r = self.agent.complete(text, max_new_tokens=200)
        wall = (time.perf_counter() - t0) * 1000
        first = lambda calls: (calls[0]["name"], calls[0].get("arguments") or {}) if calls else None
        gated = first(r.get("function_calls"))
        raw = gated or first(r.get("suppressed_calls"))
        return r, gated, raw, wall
