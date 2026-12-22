"""Benchmark a general chat model with native tool calling (Ollama /api/chat).

    .venv/bin/python bench_chat.py qwen3:8b            # both test sets
    .venv/bin/python bench_chat.py qwen3:8b --set ext  # only the extended set

Single-call set  -> results/<label>.jsonl      (same row format as bench.py, so report.py reads it)
Extended set     -> results_ext/<label>.jsonl  (multi-call, follow-up and should-ask cases;
                                                tool calls are executed through the MCP server
                                                and the results fed back, up to 4 steps per turn)
"""
import argparse
import asyncio
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import live
from bench import OLLAMA, model_size, norm_equal, score
from home import DEVICES, ROOMS, SCENES

HERE = Path(__file__).parent
SYSTEM = (
    "You are the voice assistant of a smart home. Use the tools to carry out the user's request.\n"
    f"Rooms: {', '.join(ROOMS)}. Device types: {', '.join(DEVICES)}. Scenes: {', '.join(SCENES)}.\n"
    "The main door is the door_lock in the entrance. Rule times are 24-hour HH:MM.\n"
    "If a request needs several actions or lookups, make all the tool calls.\n"
    "If a needed detail is missing (for example which room), ask one short question instead of guessing.\n"
    "If the request is not something the tools can do, say so in one short sentence and do not call a tool."
)


def chat(model, messages, tools, think):
    body = {"model": model, "messages": messages, "tools": tools, "stream": False, "think": think,
            "keep_alive": "10m", "options": {"temperature": 0, "seed": 0, "num_predict": 600}}
    req = urllib.request.Request(f"{OLLAMA}/api/chat", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=600) as r:
        out = json.loads(r.read())
    out["wall_ms"] = (time.perf_counter() - t0) * 1000
    live.emit("llm", messages=messages, reply=out["message"].get("content", ""),
              tool_calls=[c["function"] for c in out["message"].get("tool_calls") or []],
              wall_ms=round(out["wall_ms"]), prompt_tokens=out.get("prompt_eval_count", 0),
              output_tokens=out.get("eval_count", 0))
    return out


def calls_of(out):
    return [(c["function"]["name"], c["function"].get("arguments") or {})
            for c in out["message"].get("tool_calls") or []]


def match_calls(expect, got):
    """Each expected call must be matched by a distinct predicted call (exact arguments)."""
    left = list(dict.fromkeys(json.dumps(g, sort_keys=True) for g in got))  # drop exact repeats
    left = [tuple(json.loads(x)) for x in left]
    matched = 0
    for e in expect:
        for g in left:
            if score({"tool": e["tool"], "args": e["args"]}, g)["exact"]:
                left.remove(g)
                matched += 1
                break
    return matched, len(left)


async def run(model, sets, think, limit):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    label = re.sub(r"[^a-z0-9.]+", "-", model.lower()).strip("-") + ("-think" if think else "")
    params = StdioServerParameters(command=sys.executable, args=[str(HERE / "mcp_server.py")], cwd=str(HERE))
    async with stdio_client(params) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        tools = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                   "parameters": t.inputSchema}}
                 for t in (await mcp.list_tools()).tools]
        sys_msg = {"role": "system", "content": SYSTEM}
        live.reset()
        live.ctx.update(model=model, case="warm-up", set="")
        live.emit("start", tools=tools, system=SYSTEM)
        warm = chat(model, [sys_msg, {"role": "user", "content": "Hello"}], tools, think)
        load_ms = warm.get("load_duration", 0) / 1e6

        async def execute(name, args):
            try:
                res = await mcp.call_tool(name, args)
                ok, text = (not res.isError), (res.content[0].text if res.content else "")
            except Exception as e:  # noqa: BLE001
                ok, text = False, str(e)
            live.emit("tool", name=name, args=args, ok=ok, result=text[:400])
            return ok, text

        if "single" in sets:
            cases = [json.loads(l) for l in (HERE / "dataset.jsonl").read_text().splitlines()][:limit]
            rows = []
            for i, case in enumerate(cases, 1):
                live.ctx.update(case=case["id"], set="single", n=i, total=len(cases))
                out = chat(model, [sys_msg, {"role": "user", "content": case["text"]}], tools, think)
                calls = calls_of(out)
                row = {"id": case["id"], "tool": case["tool"], "style": case["style"],
                       **({"kind": case["kind"]} if "kind" in case else {}), "text": case["text"],
                       "expected_args": case["args"],
                       "raw": out["message"].get("content", "") + (" " + json.dumps(calls) if calls else ""),
                       **score(case, calls[0] if calls else None), "mcp_ok": None, "mcp_error": None,
                       "n_calls": len(calls)}
                if calls:
                    ok, text = await execute(*calls[0])
                    row["mcp_ok"], row["mcp_error"] = ok, (None if ok else text[:200])
                row.update(wall_ms=round(out["wall_ms"], 1), prompt_tokens=out.get("prompt_eval_count", 0),
                           output_tokens=out.get("eval_count", 0),
                           prompt_eval_ms=round(out.get("prompt_eval_duration", 0) / 1e6, 1),
                           eval_ms=round(out.get("eval_duration", 0) / 1e6, 1))
                rows.append(row)
                live.emit("verdict", text=case["text"], passed=row["exact"],
                          expected=[{"tool": case["tool"], "args": case["args"]}] if case["tool"] else [],
                          wall_ms=round(out["wall_ms"]))
                if i % 25 == 0 or i == len(cases):
                    print(f"  single {i}/{len(cases)} exact so far {sum(x['exact'] for x in rows)}", flush=True)
            (HERE / "results" / f"{label}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
            (HERE / "results" / f"{label}.meta.json").write_text(json.dumps(
                {"model": label, "tag": model, "size_bytes": model_size(model), "load_ms": round(load_ms, 1),
                 "n_cases": len(rows)}))

        if "ext" in sets:
            cases = [json.loads(l) for l in (HERE / "dataset_ext.jsonl").read_text().splitlines()][:limit]
            rows = []
            for i, case in enumerate(cases, 1):
                live.ctx.update(case=case["id"], set="ext:" + case["category"], n=i, total=len(cases))
                msgs, final_calls, reply, wall, first_ms, steps = [sys_msg], [], "", 0.0, None, 0
                for ti, turn in enumerate(case["turns"]):
                    last = ti == len(case["turns"]) - 1
                    msgs.append({"role": "user", "content": turn})
                    for _ in range(4):
                        out = chat(model, msgs, tools, think)
                        calls = calls_of(out)
                        msgs.append(out["message"])
                        if last:
                            wall += out["wall_ms"]
                            steps += 1
                            first_ms = first_ms or out["wall_ms"]
                            final_calls += calls
                            reply = out["message"].get("content", "")
                        if not calls:
                            break
                        for name, args in calls:
                            _, text = await execute(name, args)
                            msgs.append({"role": "tool", "tool_name": name, "content": text})
                matched, extra = match_calls(case["expect"], final_calls)
                live.emit("verdict", text=" / ".join(case["turns"]), expected=case["expect"],
                          passed=matched == len(case["expect"]) and extra == 0, wall_ms=round(wall))
                rows.append({"id": case["id"], "category": case["category"], "turns": case["turns"],
                             "expect": case["expect"], "calls": final_calls, "reply": reply,
                             "matched": matched, "extra_calls": extra,
                             "pass": matched == len(case["expect"]) and extra == 0,
                             "wall_ms": round(wall, 1), "first_ms": round(first_ms or 0, 1), "steps": steps})
            (HERE / "results_ext").mkdir(exist_ok=True)
            (HERE / "results_ext" / f"{label}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
            cats = {}
            for x in rows:
                c = cats.setdefault(x["category"], [0, 0])
                c[0] += x["pass"]
                c[1] += 1
            print("  ext:", {k: f"{a}/{b}" for k, (a, b) in cats.items()}, flush=True)
    live.emit("done")
    print("label:", label)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--set", choices=["single", "ext", "both"], default="both")
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    asyncio.run(run(a.model, ["single", "ext"] if a.set == "both" else [a.set], a.think, a.limit))
