"""MCP server (stdio) exposing three mock smart-home tools.

    create_rule        create an automation rule
    get_device_stats   status / usage of a device
    execute_scene      run a scene

Arguments are validated against the JSON schemas in home.py plus a few
semantic checks, so the benchmark can tell a well-formed call from a broken one.
"""
import json
import random
import re

import anyio
import jsonschema
import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from home import ROOM_DEVICES, TOOLS

server = Server("mock-smart-home")
RULES: list[dict] = []
SCHEMAS = {t["name"]: t["inputSchema"] for t in TOOLS}


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [types.Tool(**t) for t in TOOLS]


def _check_rule(a: dict) -> None:
    trig, val = a["trigger"], a.get("trigger_value")
    if trig == "time":
        if not val or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", val):
            raise ValueError("time trigger needs trigger_value as 24-hour HH:MM")
    if trig in ("temperature_above", "temperature_below", "no_motion"):
        if not val or not re.fullmatch(r"\d+(\.\d+)?", val):
            raise ValueError(f"{trig} needs a numeric trigger_value")
    if trig not in ("time", "sunrise", "sunset") and "trigger_room" not in a:
        raise ValueError(f"{trig} needs trigger_room")
    if a["action"] in ("set_brightness", "set_temperature") and "action_value" not in a:
        raise ValueError(f"{a['action']} needs action_value")
    if a["action_device"] not in ROOM_DEVICES[a["action_room"]]:
        raise ValueError(f"no {a['action_device']} in {a['action_room']}")


def _run(name: str, a: dict) -> dict:
    if name == "create_rule":
        _check_rule(a)
        rule = {"id": f"rule_{len(RULES) + 1}", **a}
        RULES.append(rule)
        return {"created": rule}
    if name == "get_device_stats":
        if a["device"] not in ROOM_DEVICES[a["room"]]:
            raise ValueError(f"no {a['device']} in {a['room']}")
        rnd = random.Random(json.dumps(a, sort_keys=True))
        value = {
            "status": rnd.choice(["on", "off"]),
            "energy_usage": f"{rnd.uniform(0.2, 14):.1f} kWh",
            "runtime": f"{rnd.uniform(0.5, 30):.1f} h",
            "last_activity": f"turned {rnd.choice(['on', 'off'])} at {rnd.randint(0, 23):02d}:{rnd.randint(0, 59):02d} via app",
        }[a["metric"]]
        return {**a, "value": value}
    if name == "execute_scene":
        return {"executed": a["scene"], "room": a.get("room", "whole_home")}
    raise ValueError(f"unknown tool {name}")


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    if name not in SCHEMAS:
        raise ValueError(f"unknown tool {name}")
    try:
        jsonschema.validate(arguments, SCHEMAS[name])
    except jsonschema.ValidationError as e:
        raise ValueError(f"invalid arguments: {e.message}") from None
    return [types.TextContent(type="text", text=json.dumps(_run(name, arguments)))]


async def main() -> None:
    async with stdio_server() as (r, w):
        await server.run(r, w, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
