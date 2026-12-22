"""Per-model prompt rendering and output parsing.

Every model is called through Ollama in raw mode, so the prompt each model sees
is exactly what its own chat template (or model card) produces.

    ADAPTERS[key].tag      Ollama model name
    ADAPTERS[key].render   (tools, user) -> raw prompt; tools are OpenAI-style
    ADAPTERS[key].stops    stop strings
    ADAPTERS[key].parse    (text) -> (tool_name, args) or None
"""
import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from jinja2.sandbox import ImmutableSandboxedEnvironment

from home import ROOM_DEVICES, SCENES, TOOLS

MODELS = Path(__file__).with_name("models")

# The distil-labs trained system prompt (model card), with the last sentence
# "Always respond with a tool call." replaced so a no-tool answer is allowed.
DISTIL_SYSTEM = (
    "You are a tool-calling model working on:\n"
    "<task_description>You are an on-device smart home controller. Given a natural language command "
    "from the user, call the appropriate smart home function. If the user does not specify a required "
    "value (e.g. which room or what temperature), omit that parameter from the function call. Maintain "
    "context across conversation turns to resolve pronouns and sequential commands.</task_description>\n\n"
    "Respond to the conversation history by generating an appropriate tool call that satisfies the user "
    "request. Generate only the tool call according to the provided tool schema, do not generate anything "
    "else. If no tool fits the request, answer in plain text without a tool call.\n\n"
)
HOME_SYSTEM = ("You are 'Al', a helpful AI Assistant that controls the devices in a house. "
               "Complete the following task as instructed with the information provided only.")


@dataclass
class Adapter:
    tag: str
    render: Callable[[list, str], str]
    stops: list
    parse: Callable[[str], "tuple[str, dict] | None"]


# ------------------------------------------------------------------ rendering
def _raise(msg):
    raise ValueError(msg)


_env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)
_env.filters["tojson"] = lambda x, **kw: json.dumps(x, ensure_ascii=False)
_env.globals["raise_exception"] = _raise


def _jinja_renderer(model_dir: str, **extra):
    tpl = _env.from_string((MODELS / model_dir / "chat_template.jinja").read_text())

    def render(tools, user):
        messages = [{"role": "system", "content": DISTIL_SYSTEM}, {"role": "user", "content": user}]
        # bos_token is empty because Ollama adds BOS itself when it tokenizes.
        return tpl.render(messages=messages, tools=tools, add_generation_prompt=True,
                          bos_token="", eos_token="", **extra)
    return render


_DEV_TITLE = {"light": "Light", "fan": "Fan", "ac": "AC", "curtain": "Curtains", "tv": "TV",
              "geyser": "Geyser", "door_lock": "Door Lock"}


def _home_renderer(hints: bool):
    def render(tools, user):
        services = ", ".join(
            f"{t['function']['name']}({','.join(t['function']['parameters']['properties'])})" for t in tools)
        lines = [HOME_SYSTEM, f"Services: {services}", "Devices:"]
        for room, devs in ROOM_DEVICES.items():
            for d in devs:
                lines.append(f"{d}.{room} '{room.replace('_', ' ').title()} {_DEV_TITLE[d]}' = off")
        for s in SCENES:
            lines.append(f"scene.{s} '{s.replace('_', ' ').title()}'")
        if hints:
            lines.append("Allowed values:")
            for t in tools:
                f = t["function"]
                for p, spec in f["parameters"]["properties"].items():
                    val = ", ".join(spec["enum"]) if "enum" in spec else spec.get("description", spec["type"])
                    lines.append(f"{f['name']}.{p}: {val}")
        system = "\n".join(lines)
        return f"<|system|>\n{system}<|endoftext|>\n<|user|>\n{user}<|endoftext|>\n<|assistant|>\n"
    return render


# -------------------------------------------------------------------- parsing
def _first_json(text: str):
    """First JSON object found in text, or None."""
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _from_json(obj):
    if not isinstance(obj, dict):
        return None
    name = obj.get("name") or obj.get("service")
    if not isinstance(name, str):
        return None
    args = obj.get("arguments", obj.get("parameters"))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = None
    if not isinstance(args, dict):
        args = {k: v for k, v in obj.items() if k not in ("name", "service", "arguments", "parameters")}
    return name, args


class _Gemma:
    """Parser for FunctionGemma argument syntax: {k:<escape>v<escape>,n:5,l:[..],o:{..}}"""

    def __init__(self, s):
        self.s, self.i = s, 0

    def value(self):
        s = self.s
        if s.startswith("<escape>", self.i):
            j = s.find("<escape>", self.i + 8)
            j = len(s) if j < 0 else j
            v = s[self.i + 8:j]
            self.i = j + 8
            return v
        if s.startswith("{", self.i):
            return self.obj()
        if s.startswith("[", self.i):
            self.i += 1
            out = []
            while self.i < len(s) and s[self.i] != "]":
                out.append(self.value())
                if self.i < len(s) and s[self.i] == ",":
                    self.i += 1
            self.i += 1
            return out
        m = re.compile(r"[^,}\]]*").match(s, self.i)
        self.i = m.end()
        raw = m.group().strip()
        if raw in ("true", "false"):
            return raw == "true"
        if raw in ("null", "None"):
            return None
        try:
            return int(raw)
        except ValueError:
            try:
                return float(raw)
            except ValueError:
                return raw.strip("\"'")

    def obj(self):
        s, out = self.s, {}
        self.i += 1  # {
        while self.i < len(s) and s[self.i] != "}":
            m = re.compile(r"\s*([^:,}]+?)\s*:").match(s, self.i)
            if not m:
                break
            self.i = m.end()
            out[m.group(1).replace("<escape>", "").strip("\"'")] = self.value()
            if self.i < len(s) and s[self.i] == ",":
                self.i += 1
        self.i += 1  # }
        return out


def _from_gemma(text):
    m = re.search(r"call:\s*([\w.\-]+)\s*\{", text)
    if not m:
        return None
    return m.group(1), _Gemma(text[m.end() - 1:]).obj()


def _from_pythonic(text):
    m = re.search(r"\[?\s*([A-Za-z_][\w.]*)\((.*)\)", text, re.S)
    if not m:
        return None
    # cut at the first balanced call, in case several follow
    src = f"{m.group(1).replace('.', '_')}({m.group(2)})"
    for end in [i + 1 for i, ch in enumerate(src) if ch == ")"]:
        try:
            node = ast.parse(src[:end], mode="eval").body
        except SyntaxError:
            continue
        if isinstance(node, ast.Call):
            try:
                return m.group(1), {k.arg: ast.literal_eval(k.value) for k in node.keywords if k.arg}
            except ValueError:
                return None
    return None


_TOOL_NAMES = {t["name"] for t in TOOLS}


def _home_normalise(name, args):
    """Map the Home model's entity conventions onto the tool arguments."""
    # "scene.execute_scene" -> "execute_scene"; a native service such as
    # "scene.turn_on" is kept as is, so it shows up as the wrong tool.
    if name.split(".")[-1] in _TOOL_NAMES:
        name = name.split(".")[-1]
    args = dict(args)
    target = args.pop("target_device", None)
    if isinstance(target, str) and "." in target:
        domain, obj = target.split(".", 1)
        if domain == "scene":
            args.setdefault("scene", obj)
        else:
            dev_key, room_key = (("action_device", "action_room") if name == "create_rule"
                                 else ("device", "room"))
            args.setdefault(dev_key, domain)
            args.setdefault(room_key, obj)
    if isinstance(args.get("scene"), str) and args["scene"].startswith("scene."):
        args["scene"] = args["scene"][6:]
    return name, args


def parse(text: str):
    """Find one tool call in model output, whatever format it is in."""
    text = text or ""
    # Qwen / Hermes: <tool_call>{json}</tool_call>
    m = re.search(r"<tool_call>(.*?)(?:</tool_call>|$)", text, re.S)
    if m and (r := _from_json(_first_json(m.group(1)))):
        return r
    # FunctionGemma: <start_function_call>call:name{...}<end_function_call>
    if "call:" in text and (r := _from_gemma(text)):
        return r
    # LFM: <|tool_call_start|>[name(a="b")]<|tool_call_end|>
    m = re.search(r"<\|tool_call_start\|>(.*?)(?:<\|tool_call_end\|>|$)", text, re.S)
    if m:
        body = m.group(1)
        if r := _from_pythonic(body):
            return r
        if r := _from_json(_first_json(body)):
            return r
    # Home (acon96): ```homeassistant {json} ```
    m = re.search(r"```homeassistant(.*?)(?:```|$)", text, re.S)
    if m and (r := _from_json(_first_json(m.group(1)))):
        return _home_normalise(*r)
    # bare JSON with a name, or a bare pythonic call in brackets
    if r := _from_json(_first_json(text)):
        return r
    m = re.search(r"^\s*\[\s*[A-Za-z_]\w*\(.*\)\s*\]\s*$", text, re.S)
    if m and (r := _from_pythonic(text)):
        return r
    return None


ADAPTERS = {
    "qwen3": Adapter("bench-qwen3", _jinja_renderer("qwen3", enable_thinking=False),
                     ["<|im_end|>", "<|endoftext|>"], parse),
    "functiongemma": Adapter("bench-functiongemma", _jinja_renderer("functiongemma"),
                             ["<end_of_turn>", "<end_function_call>", "<start_function_response>"], parse),
    "lfm25": Adapter("bench-lfm25", _jinja_renderer("lfm25"),
                     ["<|im_end|>", "<|tool_call_end|>"], parse),
    "home3b": Adapter("bench-home3b", _home_renderer(False), ["<|endoftext|>", "<|user|>"], parse),
    "home3b-hints": Adapter("bench-home3b", _home_renderer(True), ["<|endoftext|>", "<|user|>"], parse),
}


# ------------------------------------------------- trained-name ("alias") runs
# The model sees the tool names it was fine-tuned on; the call is translated
# back to our MCP tool names. Arguments and values stay ours.
DISTIL_ALIAS = {"execute_scene": "set_scene", "get_device_stats": "get_device_status"}
DISTIL_SYSTEM_TRAINED = DISTIL_SYSTEM.replace(
    "If no tool fits the request, answer in plain text without a tool call.",
    "Always respond with a tool call.")
INTENT_UNCLEAR = {"type": "function", "function": {
    "name": "intent_unclear", "description": "Use when the user's intent cannot be determined",
    "parameters": {"type": "object", "properties": {"reason": {
        "type": "string", "enum": ["ambiguous", "off_topic", "incomplete", "unsupported_device"],
        "description": "Why the request cannot be handled."}},
        "required": [], "additionalProperties": False}}}


def _distil_alias_renderer(model_dir: str, **extra):
    tpl = _env.from_string((MODELS / model_dir / "chat_template.jinja").read_text())

    def render(tools, user):
        shown = [{"type": "function", "function": {**t["function"],
                                                   "name": DISTIL_ALIAS.get(t["function"]["name"], t["function"]["name"])}}
                 for t in tools] + [INTENT_UNCLEAR]
        messages = [{"role": "system", "content": DISTIL_SYSTEM_TRAINED}, {"role": "user", "content": user}]
        return tpl.render(messages=messages, tools=shown, add_generation_prompt=True,
                          bos_token="", eos_token="", **extra)
    return render


def _distil_alias_parse(text):
    r = parse(text)
    if not r:
        return None
    name, args = r
    if name == "intent_unclear":  # the trained way of declining: counts as no call
        return None
    back = {v: k for k, v in DISTIL_ALIAS.items()}
    return back.get(name, name), args


def _home_native_renderer(tools, user):
    services = ["scene.turn_on()"] + [
        f"{t['function']['name']}({','.join(t['function']['parameters']['properties'])})"
        for t in tools if t["function"]["name"] != "execute_scene"]
    lines = [HOME_SYSTEM, f"Services: {', '.join(services)}", "Devices:"]
    for room, devs in ROOM_DEVICES.items():
        for d in devs:
            lines.append(f"{d}.{room} '{room.replace('_', ' ').title()} {_DEV_TITLE[d]}' = off")
    for s in SCENES:
        lines.append(f"scene.{s} '{s.replace('_', ' ').title()}' = scening")
    return f"<|system|>\n{chr(10).join(lines)}<|endoftext|>\n<|user|>\n{user}<|endoftext|>\n<|assistant|>\n"


def _home_native_parse(text):
    r = parse(text)
    if not r:
        return None
    name, args = r
    if name == "scene.turn_on":
        args = dict(args)
        for k, v in list(args.items()):  # scene id may arrive under any key
            if isinstance(v, str) and v.startswith("scene."):
                args.pop(k)
                args["scene"] = v[6:]
        return "execute_scene", args
    return name, args


ADAPTERS.update({
    "qwen3-alias": Adapter("bench-qwen3", _distil_alias_renderer("qwen3", enable_thinking=False),
                           ["<|im_end|>", "<|endoftext|>"], _distil_alias_parse),
    "functiongemma-alias": Adapter("bench-functiongemma", _distil_alias_renderer("functiongemma"),
                                   ["<end_of_turn>", "<end_function_call>", "<start_function_response>"],
                                   _distil_alias_parse),
    "lfm25-alias": Adapter("bench-lfm25", _distil_alias_renderer("lfm25"),
                           ["<|im_end|>", "<|tool_call_end|>"], _distil_alias_parse),
    "home3b-native": Adapter("bench-home3b", _home_native_renderer, ["<|endoftext|>", "<|user|>"],
                             _home_native_parse),
})
