"""Quick check: render, call Ollama, show raw output and the parsed call for each adapter."""
import json
import sys
import urllib.request

from adapters import ADAPTERS
from home import TOOLS

tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                           "parameters": t["inputSchema"]}} for t in TOOLS]
UTTERANCES = ["Run the movie night scene in the living room.",
              "How much power did the master bedroom AC use yesterday?"]


def generate(tag, prompt, stops):
    body = {"model": tag, "prompt": prompt, "raw": True, "stream": False,
            "options": {"temperature": 0, "num_predict": 200, "stop": stops}}
    req = urllib.request.Request("http://localhost:11434/api/generate", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=300))


for key in [k for k in sys.argv[1:] if not k.startswith("--")] or ADAPTERS:
    a = ADAPTERS[key]
    print(f"\n===== {key} ({a.tag})")
    for i, u in enumerate(UTTERANCES):
        prompt = a.render(tools, u)
        if i == 0 and "--prompt" in sys.argv:
            print(prompt)
        r = generate(a.tag, prompt, a.stops)
        print(f"user:   {u}\nraw:    {r['response']!r}\nparsed: {a.parse(r['response'])}"
              f"\ntokens: prompt {r.get('prompt_eval_count')} out {r.get('eval_count')}"
              f" total {r.get('total_duration', 0) / 1e6:.0f} ms")
