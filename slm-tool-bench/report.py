"""Summarise benchmark results.

    python report.py [results_dir]        (default: ./results)

Reads  <dir>/<model>.jsonl and <dir>/<model>.meta.json
Writes <dir>/summary.md and <dir>/failures_<model>.md, and prints the summary.
"""
import json
import sys
from pathlib import Path

ORDER = ["qwen3", "functiongemma", "lfm25", "home3b", "home3b-hints"]
TOOLS = ["create_rule", "get_device_stats", "execute_scene"]
STYLES = ["direct", "casual", "indirect", "hinglish"]
RULE_ARGS = ["trigger", "trigger_room", "trigger_value", "action", "action_device", "action_room",
             "action_value"]

try:
    from bench import norm_equal  # same normalisation the benchmark scores with
except Exception:
    def norm_equal(key, expected, got):
        return str(expected).strip().lower() == str(got).strip().lower()


def pct(rows, pred):
    if not rows:
        return "–"
    return f"{100 * sum(1 for r in rows if pred(r)) / len(rows):.1f}%"


def quantile(xs, q):
    if not xs:
        return 0.0
    xs = sorted(xs)
    pos = q * (len(xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def table(header, rows):
    out = ["| " + " | ".join(header) + " |",
           "|" + "|".join(["---"] + ["---:"] * (len(header) - 1)) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def load(results_dir: Path):
    names = [p.stem for p in results_dir.glob("*.jsonl")]
    names = [m for m in ORDER if m in names] + sorted(m for m in names if m not in ORDER)
    data = {}
    for m in names:
        rows = [json.loads(l) for l in (results_dir / f"{m}.jsonl").read_text().splitlines() if l.strip()]
        meta_path = results_dir / f"{m}.meta.json"
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        data[m] = (rows, meta)
    return data


def called(r):
    return r.get("pred_tool") is not None


def summary(data) -> str:
    md = ["# Small-model tool-calling benchmark\n"]
    tool_rows = {m: [r for r in rows if r.get("tool")] for m, (rows, _) in data.items()}
    none_rows = {m: [r for r in rows if not r.get("tool")] for m, (rows, _) in data.items()}

    md.append("## 1. Overall (cases that expect a tool call)\n")
    md.append(table(
        ["Model", "Cases", "Correct tool", "All expected args correct", "Exact call",
         "Accepted by MCP server", "No call produced"],
        [[m, len(t), pct(t, lambda r: r["tool_ok"]), pct(t, lambda r: r["tool_ok"] and r["args_ok"]),
          pct(t, lambda r: r["tool_ok"] and r["exact"]), pct(t, lambda r: r.get("mcp_ok") is True),
          pct(t, lambda r: not called(r))] for m, t in tool_rows.items()]))

    md.append("## 2. Per tool (correct tool / all expected args correct)\n")
    md.append(table(
        ["Model"] + TOOLS,
        [[m] + [f"{pct(s, lambda r: r['tool_ok'])} / {pct(s, lambda r: r['tool_ok'] and r['args_ok'])}"
                + f" (n={len(s)})"
                for s in ([r for r in t if r["tool"] == tool] for tool in TOOLS)]
         for m, t in tool_rows.items()]))

    md.append("## 3. Per phrasing style (all expected args correct)\n")
    md.append(table(
        ["Model"] + STYLES,
        [[m] + [f"{pct(s, lambda r: r['tool_ok'] and r['args_ok'])} (n={len(s)})"
                for s in ([r for r in t if r.get("style") == st] for st in STYLES)]
         for m, t in tool_rows.items()]))

    md.append("## 4. Cases that expect no tool call (false trigger rate)\n")
    md.append(table(
        ["Model", "Cases", "False triggers", "Off-topic", "Uncovered control"],
        [[m, len(n), pct(n, called)]
         + [f"{pct(s, called)} (n={len(s)})"
            for s in ([r for r in n if r.get("kind") == k] for k in ("off_topic", "uncovered"))]
         for m, n in none_rows.items()]))

    md.append("## 5. Latency and size (all cases)\n")
    lat = []
    for m, (rows, meta) in data.items():
        wall = [r["wall_ms"] for r in rows if r.get("wall_ms") is not None]
        ptok = [r["prompt_tokens"] for r in rows if r.get("prompt_tokens") is not None]
        otok = [r["output_tokens"] for r in rows if r.get("output_tokens") is not None]
        ev_ms = sum(r.get("eval_ms") or 0 for r in rows)
        ev_tok = sum(r.get("output_tokens") or 0 for r in rows if r.get("eval_ms"))
        size = meta.get("size_bytes")
        load_ms = meta.get("load_ms")
        lat.append([
            m,
            f"{sum(wall) / len(wall):.0f}" if wall else "–",
            f"{quantile(wall, 0.5):.0f}" if wall else "–",
            f"{quantile(wall, 0.95):.0f}" if wall else "–",
            f"{max(wall):.0f}" if wall else "–",
            f"{sum(ptok) / len(ptok):.0f}" if ptok else "–",
            f"{sum(otok) / len(otok):.0f}" if otok else "–",
            f"{ev_tok / ev_ms * 1000:.0f}" if ev_ms else "–",
            f"{size / 1e6:.0f} MB" if size else "–",
            f"{load_ms / 1000:.1f} s" if load_ms is not None else "–",
        ])
    md.append(table(
        ["Model", "Mean ms", "p50 ms", "p95 ms", "Max ms", "Prompt tokens", "Output tokens",
         "Output tokens/s", "Model size", "Load time"], lat))

    md.append("## 6. create_rule: accuracy per argument\n")
    md.append("Share of cases expecting the argument where the predicted value matched "
              "(a wrong tool or no call counts as a miss).\n")
    arg_rows = []
    for m, t in tool_rows.items():
        rules = [r for r in t if r["tool"] == "create_rule"]
        row = [m]
        for key in RULE_ARGS:
            want = [r for r in rules if key in (r.get("expected_args") or {})]

            def hit(r, key=key):
                got = r.get("pred_args") or {}
                return (r.get("pred_tool") == "create_rule" and key in got
                        and norm_equal(key, r["expected_args"][key], got[key]))
            row.append(f"{pct(want, hit)} (n={len(want)})")
        arg_rows.append(row)
    md.append(table(["Model"] + RULE_ARGS, arg_rows))
    return "\n".join(md)


def failures(model, rows) -> str:
    bad = [r for r in rows if r.get("tool") and not (r["tool_ok"] and r["args_ok"])]
    out = [f"# Failed tool cases: {model} ({len(bad)})\n"]
    for r in bad:
        raw = " ".join((r.get("raw") or "").split())
        if len(raw) > 200:
            raw = raw[:200] + "…"
        pred = (f"{r['pred_tool']}({json.dumps(r.get('pred_args') or {})})"
                if called(r) else "no call")
        out += [f"## {r['id']} ({r.get('style')})",
                f"- Text: {r['text']}",
                f"- Expected: `{r['tool']}({json.dumps(r.get('expected_args') or {})})`",
                f"- Predicted: `{pred}`",
                *([f"- MCP error: {r['mcp_error']}"] if r.get("mcp_error") else []),
                f"- Raw: `{raw}`", ""]
    return "\n".join(out)


def main():
    results_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    data = load(results_dir)
    if not data:
        sys.exit(f"no *.jsonl results in {results_dir}")
    text = summary(data)
    (results_dir / "summary.md").write_text(text)
    for m, (rows, _) in data.items():
        (results_dir / f"failures_{m}.md").write_text(failures(m, rows))
    print(text)


if __name__ == "__main__":
    main()
