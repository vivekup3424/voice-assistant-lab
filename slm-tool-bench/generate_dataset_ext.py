"""Generate dataset_ext.jsonl: harder cases for the model behind the NLU.

Each case has `turns` (user messages; earlier turns are context) and `expect`,
the tool calls the final turn should produce (order does not matter).
An empty `expect` means the model should ask or decline instead of calling a tool.
"""
import json
from pathlib import Path


def S(room, device, metric, period=None):
    return {"tool": "get_device_stats", "args": {"room": room, "device": device, "metric": metric,
                                                 **({"period": period} if period else {})}}


def X(scene, room=None):
    return {"tool": "execute_scene", "args": {"scene": scene, **({"room": room} if room else {})}}


def R(trigger, action, dev, room, t_room=None, t_val=None, a_val=None):
    a = {"trigger": trigger}
    if t_room:
        a["trigger_room"] = t_room
    if t_val is not None:
        a["trigger_value"] = str(t_val)
    a.update(action=action, action_device=dev, action_room=room)
    if a_val is not None:
        a["action_value"] = a_val
    return {"tool": "create_rule", "args": a}


C = []
add = lambda cat, turns, *expect: C.append({"category": cat, "turns": turns, "expect": list(expect)})

# two different requests in one sentence
add("two_in_one", ["Run the movie night scene in the living room and tell me if the kitchen light is on."],
    X("movie_night", "living_room"), S("kitchen", "light", "status"))
add("two_in_one", ["Start the good night scene and check whether the main door is locked."],
    X("good_night"), S("entrance", "door_lock", "status"))
add("two_in_one", ["Tell me how much power the living room AC used yesterday, and then run the relax scene."],
    S("living_room", "ac", "energy_usage", "yesterday"), X("relax"))
add("two_in_one", ["Turn on the balcony light at sunset every day, and also tell me if the balcony door is locked right now."],
    R("sunset", "turn_on", "light", "balcony"), S("balcony", "door_lock", "status"))
add("two_in_one", ["We're leaving, set the house to away, and from now on switch off the master bedroom geyser at 9 AM every day."],
    X("away"), R("time", "turn_off", "geyser", "master_bedroom", t_val="09:00"))
add("two_in_one", ["Is the guest room TV on? Also run the dinner scene in the kitchen."],
    S("guest_room", "tv", "status"), X("dinner", "kitchen"))
add("two_in_one", ["Party scene on the balcony please, and how long has the living room TV been on today?"],
    X("party", "balcony"), S("living_room", "tv", "runtime", "today"))
add("two_in_one", ["Check when the kids room AC was last used and make a rule to turn it off at midnight every day."],
    S("kids_room", "ac", "last_activity"), R("time", "turn_off", "ac", "kids_room", t_val="00:00"))

# one question that needs two lookups
add("compare", ["Did the living room AC use more power this week or last week?"],
    S("living_room", "ac", "energy_usage", "this_week"), S("living_room", "ac", "energy_usage", "last_week"))
add("compare", ["Which used more energy yesterday, the master bedroom AC or the kids room AC?"],
    S("master_bedroom", "ac", "energy_usage", "yesterday"), S("kids_room", "ac", "energy_usage", "yesterday"))
add("compare", ["Compare how long the master bedroom geyser ran today and yesterday."],
    S("master_bedroom", "geyser", "runtime", "today"), S("master_bedroom", "geyser", "runtime", "yesterday"))
add("compare", ["Are the kitchen light and the kitchen fan both on?"],
    S("kitchen", "light", "status"), S("kitchen", "fan", "status"))
add("compare", ["Between the living room TV and the guest room TV, which one ran longer this month?"],
    S("living_room", "tv", "runtime", "this_month"), S("guest_room", "tv", "runtime", "this_month"))
add("compare", ["Are both the main door and the balcony door locked?"],
    S("entrance", "door_lock", "status"), S("balcony", "door_lock", "status"))

# one sentence that needs two rules
add("multi_rule", ["Every day at sunset, turn on the balcony light and the entrance light."],
    R("sunset", "turn_on", "light", "balcony"), R("sunset", "turn_on", "light", "entrance"))
add("multi_rule", ["At 11 PM daily, turn off the living room TV and set the master bedroom AC to 24 degrees."],
    R("time", "turn_off", "tv", "living_room", t_val="23:00"),
    R("time", "set_temperature", "ac", "master_bedroom", t_val="23:00", a_val=24))
add("multi_rule", ["When the main door opens, turn on the entrance light and the living room light."],
    R("door_opened", "turn_on", "light", "entrance", t_room="entrance"),
    R("door_opened", "turn_on", "light", "living_room", t_room="entrance"))
add("multi_rule", ["If there is no motion in the living room for 20 minutes, turn off the living room light and the living room fan."],
    R("no_motion", "turn_off", "light", "living_room", t_room="living_room", t_val=20),
    R("no_motion", "turn_off", "fan", "living_room", t_room="living_room", t_val=20))

# follow-up that only makes sense with the previous turn
add("follow_up", ["Run the relax scene in the master bedroom.", "Do the same in the living room."],
    X("relax", "living_room"))
add("follow_up", ["How much power did the living room AC use today?", "And yesterday?"],
    S("living_room", "ac", "energy_usage", "yesterday"))
add("follow_up", ["Is the kitchen light on?", "What about the fan there?"],
    S("kitchen", "fan", "status"))
add("follow_up", ["Every day at 10 PM, turn off the living room TV.", "Make the same rule for the guest room TV."],
    R("time", "turn_off", "tv", "guest_room", t_val="22:00"))
add("follow_up", ["How long was the kids room AC running yesterday?", "How much energy did it use in that time?"],
    S("kids_room", "ac", "energy_usage", "yesterday"))
add("follow_up", ["When the main door opens, turn on the entrance light.", "And turn it off when the door closes."],
    R("door_closed", "turn_off", "light", "entrance", t_room="entrance"))
add("follow_up", ["Start the party scene on the balcony.", "Actually make it the whole house."],
    X("party"))
add("follow_up", ["When was the guest room TV last used?", "Same question for the one in the master bedroom."],
    S("master_bedroom", "tv", "last_activity"))

# information is missing: the right move is a question, not a call
for t in ["Turn off the light at 10 PM every day.", "Is the AC on?", "How much power did it use?",
          "Create a rule for the geyser.", "Run the scene.", "When there is motion, turn on the light.",
          "Turn it off when the door opens.", "How long was the fan running?"]:
    add("should_ask", [t])

Path(__file__).with_name("dataset_ext.jsonl").write_text(
    "".join(json.dumps({"id": f"x{i:03d}", **c}) + "\n" for i, c in enumerate(C, 1)))
print(len(C), "cases")
