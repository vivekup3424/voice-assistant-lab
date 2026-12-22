"""Mock home shared by the MCP server and the dataset generator."""

ROOMS = ["living_room", "master_bedroom", "kids_room", "guest_room", "kitchen", "balcony", "entrance"]
DEVICES = ["light", "fan", "ac", "curtain", "tv", "geyser", "door_lock"]
SCENES = ["movie_night", "good_morning", "good_night", "away", "party", "dinner", "relax", "welcome_home"]

METRICS = ["status", "energy_usage", "runtime", "last_activity"]
PERIODS = ["today", "yesterday", "this_week", "last_week", "this_month"]

TRIGGERS = [
    "time", "sunrise", "sunset",
    "motion_detected", "no_motion",
    "door_opened", "door_closed",
    "temperature_above", "temperature_below",
]
ACTIONS = ["turn_on", "turn_off", "set_brightness", "set_temperature", "open", "close"]

# Which device types exist in which room (used by the generator and by the
# device list shown to models that expect one).
ROOM_DEVICES = {
    "living_room": ["light", "fan", "ac", "curtain", "tv"],
    "master_bedroom": ["light", "fan", "ac", "curtain", "tv", "geyser"],
    "kids_room": ["light", "fan", "ac", "geyser"],
    "guest_room": ["light", "fan", "ac", "tv", "geyser"],
    "kitchen": ["light", "fan"],
    "balcony": ["light", "door_lock"],
    "entrance": ["light", "door_lock"],
}

TOOLS = [
    {
        "name": "create_rule",
        "description": "Create an automation rule: when the trigger happens, perform one action on one device.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "trigger": {"type": "string", "enum": TRIGGERS,
                            "description": "What starts the rule."},
                "trigger_room": {"type": "string", "enum": ROOMS,
                                 "description": "Room of the motion, door or temperature sensor. Omit for time, sunrise and sunset."},
                "trigger_value": {"type": "string",
                                  "description": "24-hour HH:MM for a time trigger, degrees Celsius for a temperature trigger, minutes for no_motion. Omit otherwise."},
                "action": {"type": "string", "enum": ACTIONS,
                           "description": "What to do when the rule fires."},
                "action_device": {"type": "string", "enum": DEVICES,
                                  "description": "Type of device to act on."},
                "action_room": {"type": "string", "enum": ROOMS,
                                "description": "Room of the device to act on."},
                "action_value": {"type": "integer",
                                 "description": "Brightness percent for set_brightness, degrees Celsius for set_temperature. Omit otherwise."},
            },
            "required": ["trigger", "action", "action_device", "action_room"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_device_stats",
        "description": "Get the status or usage statistics of one device in one room.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "room": {"type": "string", "enum": ROOMS, "description": "Room the device is in."},
                "device": {"type": "string", "enum": DEVICES, "description": "Type of device."},
                "metric": {"type": "string", "enum": METRICS,
                           "description": "status = current state, energy_usage = power consumed, runtime = how long it was on, last_activity = when and by whom it was last used."},
                "period": {"type": "string", "enum": PERIODS,
                           "description": "Time period for energy_usage and runtime. Omit for status and last_activity."},
            },
            "required": ["room", "device", "metric"],
            "additionalProperties": False,
        },
    },
    {
        "name": "execute_scene",
        "description": "Run a predefined scene, in one room or in the whole home.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scene": {"type": "string", "enum": SCENES, "description": "Scene to run."},
                "room": {"type": "string", "enum": ROOMS,
                         "description": "Room to run the scene in. Omit for the whole home."},
            },
            "required": ["scene"],
            "additionalProperties": False,
        },
    },
]
