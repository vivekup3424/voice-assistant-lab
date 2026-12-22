"""Live viewer for benchmark runs.

    .venv/bin/python viewer.py        # then open http://localhost:8765

Reads logs/live.jsonl (written by live.py) and shows each case as it happens:
what was sent to the model, what it answered, the MCP tool call and result, and the verdict.
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

LOG = Path(__file__).parent / "logs" / "live.jsonl"
PORT = 8765

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Benchmark live view</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { --bg:#f6f7f9; --card:#fff; --ink:#1c2330; --dim:#667085; --line:#e3e6eb; --ok:#12805c; --bad:#c0392b;
          --run:#b7791f; --chip:#eef1f5; --code:#f3f5f8; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#12151b; --card:#1b2029; --ink:#e7eaf0; --dim:#98a2b3; --line:#2b323e; --ok:#4cc38a; --bad:#ff7b6b;
            --run:#e0a83c; --chip:#262d39; --code:#151a22; } }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--ink); font:14px/1.45 -apple-system, "Segoe UI", sans-serif; }
  header { position:sticky; top:0; z-index:2; background:var(--card); border-bottom:1px solid var(--line);
           padding:12px 20px; display:flex; flex-wrap:wrap; gap:8px 22px; align-items:center; }
  header h1 { font-size:15px; margin:0; }
  .stat { color:var(--dim); } .stat b { color:var(--ink); font-variant-numeric:tabular-nums; }
  .bar { flex:1 1 160px; height:6px; background:var(--chip); border-radius:3px; overflow:hidden; min-width:120px; }
  .bar i { display:block; height:100%; background:var(--ok); width:0; }
  label { color:var(--dim); user-select:none; }
  main { max-width:1000px; margin:0 auto; padding:16px 20px 60px; }
  .card { background:var(--card); border:1px solid var(--line); border-left:4px solid var(--run); border-radius:8px;
          padding:12px 14px; margin-bottom:12px; }
  .card.pass { border-left-color:var(--ok); } .card.fail { border-left-color:var(--bad); }
  .head { display:flex; gap:10px; align-items:baseline; flex-wrap:wrap; }
  .id { font-weight:600; } .chip { background:var(--chip); border-radius:10px; padding:1px 8px; font-size:12px; color:var(--dim); }
  .badge { margin-left:auto; font-weight:600; font-size:12px; color:var(--run); }
  .pass .badge { color:var(--ok); } .fail .badge { color:var(--bad); }
  .row { display:grid; grid-template-columns:92px 1fr; gap:10px; padding:6px 0; border-top:1px dashed var(--line); margin-top:6px; }
  .row > span { color:var(--dim); font-size:12px; padding-top:2px; }
  pre { margin:0; white-space:pre-wrap; word-break:break-word; background:var(--code); border-radius:6px; padding:6px 8px;
        font:12.5px/1.45 ui-monospace, Menlo, monospace; }
  .say { font-size:14px; } .dim { color:var(--dim); } .err { color:var(--bad); }
  details summary { cursor:pointer; color:var(--dim); font-size:12px; }
  #empty { color:var(--dim); padding:40px 0; text-align:center; }
</style></head><body>
<header>
  <h1 id="title">Benchmark live view</h1>
  <span class="stat">Case <b id="n">0</b> of <b id="total">0</b></span>
  <span class="stat">Passed <b id="pass">0</b></span>
  <span class="stat">Failed <b id="fail">0</b></span>
  <span class="stat">Median <b id="med">–</b></span>
  <div class="bar"><i id="bar"></i></div>
  <label><input type="checkbox" id="onlyfail"> Failures only</label>
  <label><input type="checkbox" id="follow" checked> Newest first, follow</label>
</header>
<main><div id="empty">Waiting for a run to start…</div><div id="cards"></div></main>
<script>
const $ = id => document.getElementById(id);
let since = 0, cards = {}, pass = 0, fail = 0, times = [], startTs = null;
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const j = v => JSON.stringify(v, null, 1).replace(/\n\s*/g, " ");
function row(card, name, node) { const r = el("div", "row"); r.append(el("span", "", name), node); card.append(r); return r; }
function card(ev) {
  const key = ev.set + "|" + ev.case;
  if (cards[key]) return cards[key];
  const c = el("div", "card"), h = el("div", "head");
  h.append(el("span", "id", ev.case), el("span", "chip", ev.set || "warm-up"), el("span", "chip", ev.model), el("span", "badge", "running"));
  c.append(h); cards[key] = c;
  $("follow").checked ? $("cards").prepend(c) : $("cards").append(c);
  return c;
}
function handle(ev) {
  if (ev.type === "start") {
    $("cards").textContent = ""; cards = {}; pass = fail = 0; times = [];
    $("title").textContent = "Live: " + ev.model; $("empty").style.display = "none";
    const c = card({set: "", case: "setup", model: ev.model}); c.classList.add("pass"); c.querySelector(".badge").textContent = "setup";
    row(c, "System prompt", el("pre", "", ev.system));
    const d = el("details"); d.append(el("summary", "", "Tool schemas sent with every request (" + ev.tools.length + ")"), el("pre", "", JSON.stringify(ev.tools, null, 2)));
    row(c, "Tools", d); return;
  }
  if (ev.type === "done") { $("title").textContent += " (finished)"; return; }
  const c = card(ev);
  if (ev.n) { $("n").textContent = ev.n; $("total").textContent = ev.total; $("bar").style.width = (100 * ev.n / ev.total) + "%"; }
  if (ev.type === "llm") {
    const last = ev.messages[ev.messages.length - 1];
    const req = el("div"); req.append(el("div", "say", (last.role === "tool" ? "(tool result returned to model)" : last.content)));
    const d = el("details"); d.append(el("summary", "", "Full request: " + ev.messages.length + " messages"), el("pre", "", JSON.stringify(ev.messages, null, 2)));
    req.append(d); row(c, "Request", req);
    const res = el("div");
    for (const t of ev.tool_calls) res.append(el("pre", "", t.name + "(" + j(t.arguments) + ")"));
    if (ev.reply) res.append(el("div", "say", ev.reply));
    if (!ev.tool_calls.length && !ev.reply) res.append(el("div", "dim", "(empty reply)"));
    res.append(el("div", "dim", ev.wall_ms + " ms · " + ev.prompt_tokens + " prompt tokens · " + ev.output_tokens + " output tokens"));
    row(c, "Response", res);
  } else if (ev.type === "tool") {
    const n = el("div"); n.append(el("pre", ev.ok ? "" : "err", (ev.ok ? "accepted: " : "rejected: ") + ev.result));
    row(c, "MCP server", n);
  } else if (ev.type === "verdict") {
    c.classList.add(ev.passed ? "pass" : "fail"); c.querySelector(".badge").textContent = ev.passed ? "PASS" : "FAIL";
    ev.passed ? pass++ : fail++; times.push(ev.wall_ms); times.sort((a, b) => a - b);
    $("pass").textContent = pass; $("fail").textContent = fail; $("med").textContent = times[times.length >> 1] + " ms";
    const exp = el("div");
    if (ev.expected.length) for (const e of ev.expected) exp.append(el("pre", "", e.tool + "(" + j(e.args) + ")"));
    else exp.append(el("div", "dim", "No tool call: it should ask or decline"));
    row(c, "Expected", exp); filter();
  }
}
function filter() { const f = $("onlyfail").checked; for (const c of Object.values(cards)) c.style.display = f && !c.classList.contains("fail") ? "none" : ""; }
$("onlyfail").onchange = filter;
async function poll() {
  try {
    const r = await (await fetch("/events?since=" + since)).json();
    if (r.reset) { since = 0; } else { r.events.forEach(handle); since = r.next; }
  } catch (e) {}
  setTimeout(poll, 700);
}
poll();
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep the terminal quiet
        pass

    def _send(self, body: bytes, ctype: str):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/events":
            since = int(parse_qs(url.query).get("since", ["0"])[0])
            data = LOG.read_bytes() if LOG.exists() else b""
            if since > len(data):  # log was truncated by a new run
                return self._send(b'{"reset": true}', "application/json")
            chunk = data[since:]
            end = chunk.rfind(b"\n") + 1  # only complete lines
            events = [json.loads(l) for l in chunk[:end].splitlines() if l.strip()]
            return self._send(json.dumps({"events": events, "next": since + end}).encode(), "application/json")
        self._send(PAGE.encode(), "text/html; charset=utf-8")


if __name__ == "__main__":
    print(f"viewer on http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
