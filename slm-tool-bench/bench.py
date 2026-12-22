"""Run the dataset through each model via Ollama and score the tool calls.

    .venv/bin/python bench.py                 # all models, one after another
    .venv/bin/python bench.py qwen3 --limit 10

Tool schemas come from the MCP server (list_tools). Every predicted call is
also sent to the MCP server (call_tool) to see whether it is accepted.
Results go to results/<model>.jsonl and results/<model>.meta.json.
"""
import argparse
import asyncio
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
OLLAMA = "http://localhost:11434"


# ------------------------------------------------------------------- scoring
def _norm_str(v) -> str:
    return re.sub(r"[\s\-]+", "_", str(v).strip().lower())


def _to_hhmm(v) -> str | None:
    s = str(v).strip().lower().replace(".", "")
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?(?::\d{2})?\s*(am|pm)?", s)
    if not m:
        return None
    h, mi, ap = int(m[1]), int(m[2] or 0), m[3]
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def _to_num(v) -> float | None:
    m = re.search(r"-?\d+(\.\d+)?", str(v))
    return float(m[0]) if m else None


def norm_equal(key: str, expected, got) -> bool:
    """Compare one argument value after light normalisation."""
    if got is None:
        return False
    if key == "trigger_value":
        if re.fullmatch(r"\d\d:\d\d", str(expected)):
            return _to_hhmm(got) == expected
        return _to_num(got) == _to_num(expected)
    if key == "action_value":
        return _to_num(got) == _to_num(expected)
    return _norm_str(got) == _norm_str(expected)


def score(case: dict, pred) -> dict:
    exp_tool, exp_args = case["tool"], case["args"]
    pred_tool, pred_args = pred if pred else (None, {})
    if not isinstance(pred_args, dict):
        pred_args = {}
    tool_ok = pred_tool == exp_tool
    args_ok = tool_ok and all(norm_equal(k, v, pred_args.get(k)) for k, v in exp_args.items())
    extras = [k for k, v in pred_args.items() if k not in exp_args and v not in (None, "", [])]
    return {"pred_tool": pred_tool, "pred_args": pred_args, "tool_ok": tool_ok,
            "args_ok": args_ok, "exact": args_ok and not extras}


# -------------------------------------------------------------------- ollama
def generate(tag: str, prompt: str, stops: list[str], keep_alive="10m") -> dict:
    body = {"model": tag, "prompt": prompt, "raw": True, "stream": False, "keep_alive": keep_alive,
            "options": {"temperature": 0, "seed": 0, "num_predict": 200, "stop": stops}}
    req = urllib.request.Request(f"{OLLAMA}/api/generate", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=300) as r:
        out = json.loads(r.read())
    out["wall_ms"] = (time.perf_counter() - t0) * 1000
    return out


def model_size(tag: str) -> int | None:
    with urllib.request.urlopen(f"{OLLAMA}/api/tags") as r:
        for m in json.loads(r.read())["models"]:
            if m["name"].split(":")[0] == tag.split(":")[0]:
                return m["size"]
    return None


# ---------------------------------------------------------------------- main
async def run(models: list[str], limit: int | None) -> None:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    from adapters import ADAPTERS

    cases = [json.loads(l) for l in (HERE / "dataset.jsonl").read_text().splitlines()][:limit]
    (HERE / "results").mkdir(exist_ok=True)
    params = StdioServerParameters(command=sys.executable, args=[str(HERE / "mcp_server.py")], cwd=str(HERE))

    async with stdio_client(params) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        tools = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                   "parameters": t.inputSchema}}
                 for t in (await mcp.list_tools()).tools]
        print("MCP tools:", [t["function"]["name"] for t in tools])

        async def mcp_check(row):
            if not row["pred_tool"]:
                return
            try:
                res = await mcp.call_tool(row["pred_tool"], row["pred_args"])
                row["mcp_ok"] = not res.isError
                if res.isError:
                    row["mcp_error"] = res.content[0].text[:200] if res.content else "error"
            except Exception as e:  # noqa: BLE001
                row["mcp_ok"], row["mcp_error"] = False, str(e)[:200]

        for name in [m for m in models if m.startswith("needle3")]:
            # In-process Cactus engine. `needle3` = default weights; `needle3@path.cact` = a built rung.
            from needle_backend import Needle
            label, _, weights = name.partition("@")
            if weights:
                label = Path(weights).stem
            nd = Needle(tools, weights or None)
            out = {label: [], f"{label}-raw": []}
            for case in cases:
                r, gated, raw, wall = nd.call(case["text"])
                for key, pred in ((label, gated), (f"{label}-raw", raw)):
                    row = {"id": case["id"], "tool": case["tool"], "style": case["style"],
                           **({"kind": case["kind"]} if "kind" in case else {}),
                           "text": case["text"], "expected_args": case["args"], "raw": json.dumps(r),
                           **score(case, pred), "mcp_ok": None, "mcp_error": None}
                    await mcp_check(row)
                    row.update(wall_ms=round(wall, 1), prompt_tokens=0, output_tokens=0, prompt_eval_ms=0,
                               eval_ms=0, confidence=r.get("confidence"), decode_tps=r.get("decode_tps"),
                               prefill_tps=r.get("prefill_tps"), peak_ram_mb=r.get("peak_ram_mb"))
                    out[key].append(row)
            size = Path(weights).stat().st_size if weights else next(
                (f.stat().st_size for f in Path.home().glob(".cache/cactus/models/needle3/*/needle3.cact")), None)
            for key, rows in out.items():
                (HERE / "results" / f"{key}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
                (HERE / "results" / f"{key}.meta.json").write_text(json.dumps(
                    {"model": key, "tag": "cactus:" + (weights or "needle3"), "size_bytes": size,
                     "load_ms": round(nd.load_ms, 1), "n_cases": len(rows)}))
                print(f"  {key}: {len(rows)} cases, correct {sum(x['args_ok'] for x in rows)}", flush=True)
        models = [m for m in models if not m.startswith("needle3")] or ([] if models else list(ADAPTERS))

        for name in models:
            ad = ADAPTERS[name]
            warm = generate(ad.tag, ad.render(tools, "Hello"), ad.stops)  # loads the model, fills the prompt cache
            load_ms = warm.get("load_duration", 0) / 1e6
            rows = []
            for i, case in enumerate(cases, 1):
                out = generate(ad.tag, ad.render(tools, case["text"]), ad.stops)
                raw = out.get("response", "")
                row = {"id": case["id"], "tool": case["tool"], "style": case["style"],
                       **({"kind": case["kind"]} if "kind" in case else {}),
                       "text": case["text"], "expected_args": case["args"], "raw": raw,
                       **score(case, ad.parse(raw)), "mcp_ok": None, "mcp_error": None}
                await mcp_check(row)
                row.update(wall_ms=round(out["wall_ms"], 1),
                           prompt_tokens=out.get("prompt_eval_count", 0),
                           output_tokens=out.get("eval_count", 0),
                           prompt_eval_ms=round(out.get("prompt_eval_duration", 0) / 1e6, 1),
                           eval_ms=round(out.get("eval_duration", 0) / 1e6, 1))
                rows.append(row)
                if i % 25 == 0 or i == len(cases):
                    ok = sum(x["args_ok"] for x in rows)
                    print(f"  {name}: {i}/{len(cases)}  correct so far {ok}", flush=True)
            (HERE / "results" / f"{name}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
            (HERE / "results" / f"{name}.meta.json").write_text(json.dumps(
                {"model": name, "tag": ad.tag, "size_bytes": model_size(ad.tag),
                 "load_ms": round(load_ms, 1), "n_cases": len(rows)}))
            generate(ad.tag, "", [], keep_alive=0)  # unload before the next model


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    asyncio.run(run(a.models, a.limit))
