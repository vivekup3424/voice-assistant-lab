"""Generate dataset.jsonl: utterance -> expected tool call.

Deterministic (fixed seed). Each case has a style tag:
  direct    command names the tool's concepts plainly
  casual    looser wording, same information
  indirect  intent has to be inferred
  hinglish  Hindi-English mix
  none      no tool should be called (off-topic, or control the 3 tools do not cover)
"""
import json
import random
from pathlib import Path

from home import ROOM_DEVICES, ROOMS

rng = random.Random(7)
cases: list[dict] = []

ROOM_SAY = {r: r.replace("_", " ") for r in ROOMS}
DEV_SAY = {"light": "light", "fan": "fan", "ac": "AC", "curtain": "curtains", "tv": "TV",
           "geyser": "geyser", "door_lock": "door lock"}
TIMES = [("6 AM", "06:00"), ("6:30 in the morning", "06:30"), ("7 AM", "07:00"), ("9 AM", "09:00"),
         ("noon", "12:00"), ("5:30 PM", "17:30"), ("7 PM", "19:00"), ("10 PM", "22:00"),
         ("11 at night", "23:00"), ("midnight", "00:00"), ("10:45 PM", "22:45")]
PERIOD_SAY = {"today": "today", "yesterday": "yesterday", "this_week": "this week",
              "last_week": "last week", "this_month": "this month"}


def add(tool, args, style, text):
    cases.append({"tool": tool, "args": args, "style": style, "text": text})


def pick_room_dev(devs):
    room = rng.choice([r for r in ROOMS if set(ROOM_DEVICES[r]) & set(devs)])
    dev = rng.choice([d for d in ROOM_DEVICES[room] if d in devs])
    return room, dev


def say(room, dev):
    if dev == "door_lock":
        return "main door lock" if room == "entrance" else "balcony door lock"
    return f"{ROOM_SAY[room]} {DEV_SAY[dev]}"


# ---------------------------------------------------------------- create_rule
def rule(trigger, action, dev, room, t_room=None, t_val=None, a_val=None):
    a = {"trigger": trigger}
    if t_room:
        a["trigger_room"] = t_room
    if t_val is not None:
        a["trigger_value"] = str(t_val)
    a.update(action=action, action_device=dev, action_room=room)
    if a_val is not None:
        a["action_value"] = a_val
    return a


ONOFF = ["light", "fan", "ac", "tv", "geyser"]
time_templates = [
    ("direct", "Every day at {t}, turn {s} the {d}."),
    ("direct", "Create a rule to turn {s} the {d} at {t} daily."),
    ("casual", "can you make the {d} switch {s} automatically at {t} every day"),
    ("casual", "I want the {d} to go {s} at {t} every single day"),
]
for i in range(10):
    style, tpl = time_templates[i % len(time_templates)]
    room, dev = pick_room_dev(ONOFF)
    t_say, t = rng.choice(TIMES)
    s = rng.choice(["on", "off"])
    add("create_rule", rule("time", f"turn_{s}", dev, room, t_val=t), style,
        tpl.format(t=t_say, s=s, d=say(room, dev)))

for room in ["balcony", "entrance", "living_room"]:
    add("create_rule", rule("sunset", "turn_on", "light", room), "direct",
        f"Turn on the {ROOM_SAY[room]} light at sunset every day.")
add("create_rule", rule("sunrise", "turn_off", "light", "balcony"), "direct",
    "Switch off the balcony light at sunrise every day.")
add("create_rule", rule("sunrise", "open", "curtain", "living_room"), "direct",
    "Every morning at sunrise, open the living room curtains.")
add("create_rule", rule("sunset", "close", "curtain", "master_bedroom"), "direct",
    "Close the master bedroom curtains every evening at sunset.")
add("create_rule", rule("time", "open", "curtain", "master_bedroom", t_val="07:00"), "casual",
    "open up the master bedroom curtains at 7 in the morning every day please")

for room, t_say, t, n in [("master_bedroom", "10 PM", "22:00", 30), ("living_room", "9 PM", "21:00", 50),
                          ("kids_room", "8:30 PM", "20:30", 20)]:
    add("create_rule", rule("time", "set_brightness", "light", room, t_val=t, a_val=n), "direct",
        f"At {t_say} every night, dim the {ROOM_SAY[room]} light to {n} percent.")
for room, t_say, t, n in [("master_bedroom", "11 PM", "23:00", 24), ("guest_room", "2 PM", "14:00", 22),
                          ("living_room", "6 PM", "18:00", 25)]:
    add("create_rule", rule("time", "set_temperature", "ac", room, t_val=t, a_val=n), "direct",
        f"Set the {ROOM_SAY[room]} AC to {n} degrees at {t_say} every day.")

for room in ["kitchen", "entrance", "kids_room", "balcony"]:
    add("create_rule", rule("motion_detected", "turn_on", "light", room, t_room=room), "direct",
        f"When motion is detected in the {ROOM_SAY[room]}, turn on the {ROOM_SAY[room]} light.")
add("create_rule", rule("motion_detected", "turn_on", "light", "living_room", t_room="entrance"), "direct",
    "If there is motion at the entrance, turn on the living room light.")
add("create_rule", rule("motion_detected", "turn_on", "fan", "guest_room", t_room="guest_room"), "casual",
    "whenever someone walks into the guest room, get the guest room fan going")

for room, dev, n in [("living_room", "light", 15), ("kitchen", "fan", 10), ("master_bedroom", "ac", 30),
                     ("kids_room", "light", 20), ("guest_room", "ac", 45)]:
    add("create_rule", rule("no_motion", "turn_off", dev, room, t_room=room, t_val=n), "direct",
        f"If there's no motion in the {ROOM_SAY[room]} for {n} minutes, turn off the {say(room, dev)}.")

add("create_rule", rule("door_opened", "turn_on", "light", "entrance", t_room="entrance"), "direct",
    "When the main door opens, turn on the entrance light.")
add("create_rule", rule("door_opened", "turn_on", "light", "living_room", t_room="entrance"), "direct",
    "Whenever the main door is opened, switch on the living room light.")
add("create_rule", rule("door_closed", "turn_off", "light", "entrance", t_room="entrance"), "direct",
    "When the main door closes, turn off the entrance light.")
add("create_rule", rule("door_opened", "turn_off", "ac", "living_room", t_room="balcony"), "direct",
    "If the balcony door is opened, turn off the living room AC.")
add("create_rule", rule("door_closed", "turn_on", "ac", "living_room", t_room="balcony"), "direct",
    "Once the balcony door is closed, turn the living room AC back on.")

for room, dev, n in [("master_bedroom", "ac", 28), ("kids_room", "fan", 27), ("living_room", "ac", 30)]:
    add("create_rule", rule("temperature_above", "turn_on", dev, room, t_room=room, t_val=n), "direct",
        f"If the {ROOM_SAY[room]} temperature goes above {n} degrees, turn on the {say(room, dev)}.")
for room, dev, n in [("kids_room", "ac", 22), ("guest_room", "fan", 20)]:
    add("create_rule", rule("temperature_below", "turn_off", dev, room, t_room=room, t_val=n), "direct",
        f"When the {ROOM_SAY[room]} temperature drops below {n} degrees, turn off the {say(room, dev)}.")

for args, text in [
    (rule("time", "turn_off", "geyser", "master_bedroom", t_val="09:00"),
     "I keep forgetting the master bedroom geyser on. Make it switch off by itself at 9 AM every day."),
    (rule("time", "turn_off", "tv", "guest_room", t_val="22:00"),
     "Nobody should be watching TV late in the guest room. Shut that TV at 10 PM every night."),
    (rule("no_motion", "turn_off", "light", "kitchen", t_room="kitchen", t_val=5),
     "Nobody needs the kitchen light when the kitchen has been empty for 5 minutes, so switch it off then."),
    (rule("door_opened", "turn_on", "light", "entrance", t_room="entrance"),
     "I don't want to walk into a dark house. Put the entrance light on whenever the main door opens."),
    (rule("temperature_above", "turn_on", "fan", "kids_room", t_room="kids_room", t_val=28),
     "It gets stuffy in the kids room above 28 degrees, so get the fan there going when that happens."),
    (rule("sunrise", "open", "curtain", "master_bedroom"),
     "I'd like to wake up with daylight, so let the master bedroom curtains open at sunrise daily."),
]:
    add("create_rule", args, "indirect", text)

for args, text in [
    (rule("time", "turn_off", "ac", "living_room", t_val="23:00"),
     "Roz raat 11 baje living room ka AC band kar do."),
    (rule("door_opened", "turn_on", "light", "entrance", t_room="entrance"),
     "Jab main door khule to entrance ki light on kar do."),
    (rule("no_motion", "turn_off", "light", "kitchen", t_room="kitchen", t_val=10),
     "Agar kitchen mein 10 minute tak koi motion na ho to kitchen ki light band kar dena."),
    (rule("time", "turn_on", "geyser", "master_bedroom", t_val="06:00"),
     "Har subah 6 baje master bedroom ka geyser on kar do."),
    (rule("sunset", "turn_on", "light", "balcony"),
     "Roz sunset pe balcony ki light on kar diya karo."),
    (rule("temperature_above", "turn_on", "ac", "kids_room", t_room="kids_room", t_val=27),
     "Agar kids room ka temperature 27 degree se upar jaye to kids room ka AC on kar do."),
]:
    add("create_rule", args, "hinglish", text)

# ----------------------------------------------------------- get_device_stats
def stats(room, dev, metric, period=None):
    a = {"room": room, "device": dev, "metric": metric}
    if period:
        a["period"] = period
    return a


ALL = ["light", "fan", "ac", "curtain", "tv", "geyser"]
POWER = ["light", "fan", "ac", "tv", "geyser"]
status_tpl = [("direct", "Is the {d} on?"), ("direct", "What's the status of the {d}?"),
              ("direct", "Check the current state of the {d}."), ("casual", "did I leave the {d} on?"),
              ("casual", "hey is the {d} still running right now")]
for i in range(8):
    style, tpl = status_tpl[i % len(status_tpl)]
    room, dev = pick_room_dev(POWER)
    add("get_device_stats", stats(room, dev, "status"), style, tpl.format(d=say(room, dev)))
add("get_device_stats", stats("entrance", "door_lock", "status"), "direct", "Is the main door locked?")
add("get_device_stats", stats("balcony", "door_lock", "status"), "casual", "did someone lock the balcony door?")
add("get_device_stats", stats("living_room", "curtain", "status"), "direct", "Are the living room curtains open?")

energy_tpl = [("direct", "How much power did the {d} use {p}?"),
              ("direct", "Show me the energy consumption of the {d} for {p}."),
              ("casual", "how many units has the {d} burned {p}"),
              ("indirect", "Is the {d} eating a lot of electricity {p}?")]
for i in range(10):
    style, tpl = energy_tpl[i % len(energy_tpl)]
    room, dev = pick_room_dev(POWER)
    p = rng.choice(list(PERIOD_SAY))
    add("get_device_stats", stats(room, dev, "energy_usage", p), style,
        tpl.format(d=say(room, dev), p=PERIOD_SAY[p]))

runtime_tpl = [("direct", "How long was the {d} running {p}?"),
               ("direct", "How many hours has the {d} been on {p}?"),
               ("casual", "total time the {d} stayed on {p}?")]
for i in range(8):
    style, tpl = runtime_tpl[i % len(runtime_tpl)]
    room, dev = pick_room_dev(POWER)
    p = rng.choice(list(PERIOD_SAY))
    add("get_device_stats", stats(room, dev, "runtime", p), style,
        tpl.format(d=say(room, dev), p=PERIOD_SAY[p]))

last_tpl = [("direct", "When was the {d} last used?"), ("direct", "Who last switched on the {d}?"),
            ("casual", "when did someone last touch the {d}")]
for i in range(6):
    style, tpl = last_tpl[i % len(last_tpl)]
    room, dev = pick_room_dev(ALL)
    add("get_device_stats", stats(room, dev, "last_activity"), style, tpl.format(d=say(room, dev)))
add("get_device_stats", stats("entrance", "door_lock", "last_activity"), "direct",
    "Who was the last person to unlock the main door?")

for args, text in [
    (stats("master_bedroom", "geyser", "status"),
     "I'm already in the car and I can't remember about the master bedroom geyser."),
    (stats("living_room", "ac", "energy_usage", "this_month"),
     "My bill looks high. What is the living room AC costing me in power this month?"),
    (stats("kids_room", "ac", "runtime", "yesterday"),
     "Did the kids room AC run the whole day yesterday? Tell me the hours."),
    (stats("guest_room", "tv", "last_activity"),
     "Nobody is staying in the guest room, so I'm curious when its TV was last on."),
]:
    add("get_device_stats", args, "indirect", text)

for args, text in [
    (stats("kitchen", "light", "status"), "Kitchen ki light on hai kya?"),
    (stats("living_room", "ac", "energy_usage", "last_week"),
     "Living room ke AC ne last week kitni bijli use ki?"),
    (stats("master_bedroom", "geyser", "runtime", "today"),
     "Master bedroom ka geyser today kitni der chala?"),
    (stats("guest_room", "fan", "status"), "Guest room ka fan chal raha hai kya abhi?"),
    (stats("entrance", "door_lock", "status"), "Main door lock hai ya nahi?"),
]:
    add("get_device_stats", args, "hinglish", text)

# -------------------------------------------------------------- execute_scene
def scene(name, room=None):
    return {"scene": name, **({"room": room} if room else {})}


SCENE_SAY = {"movie_night": "movie night", "good_morning": "good morning", "good_night": "good night",
             "away": "away", "party": "party", "dinner": "dinner", "relax": "relax",
             "welcome_home": "welcome home"}
scene_tpl = ["Run the {s} scene.", "Activate the {s} scene.", "Turn on {s} mode.", "Start {s}."]
for i, s in enumerate(SCENE_SAY):
    add("execute_scene", scene(s), "direct", scene_tpl[i % 4].format(s=SCENE_SAY[s]))
for s, room in [("movie_night", "living_room"), ("relax", "master_bedroom"), ("party", "balcony"),
                ("dinner", "kitchen"), ("good_night", "kids_room"), ("good_morning", "guest_room")]:
    add("execute_scene", scene(s, room), "direct", f"Run the {SCENE_SAY[s]} scene in the {ROOM_SAY[room]}.")
for s, room, text in [
    ("movie_night", None, "put on movie night please"),
    ("party", None, "party mode, let's go"),
    ("good_night", None, "trigger good night for the house"),
    ("away", None, "switch the home to away"),
    ("relax", "living_room", "relax scene for the living room pls"),
    ("dinner", None, "can you fire the dinner scene"),
    ("welcome_home", None, "do the welcome home thing"),
    ("good_morning", "master_bedroom", "good morning scene, master bedroom only"),
]:
    add("execute_scene", scene(s, room), "casual", text)
for s, room, text in [
    ("movie_night", None, "We're about to watch a film, set the house up for it."),
    ("movie_night", "living_room", "Film is starting in the living room, set the mood there."),
    ("good_morning", None, "I just woke up, get the house ready for the day."),
    ("good_night", None, "I'm going to sleep now, shut the house down for the night."),
    ("good_night", "kids_room", "The children are going to bed, do the bedtime setup in the kids room."),
    ("away", None, "We're all heading out and nobody will be home."),
    ("away", None, "I'm leaving for work now, the house will be empty."),
    ("party", None, "Friends are coming over to celebrate tonight, get the house in the mood."),
    ("dinner", None, "We're sitting down to eat now."),
    ("relax", None, "Long day. I just want to unwind."),
    ("relax", "master_bedroom", "I need some calm, quiet time in the master bedroom."),
    ("welcome_home", None, "I'm back home."),
    ("welcome_home", None, "We just walked in through the front door after our trip."),
]:
    add("execute_scene", scene(s, room), "indirect", text)
for s, room, text in [
    ("movie_night", None, "Movie night scene chalu karo."),
    ("good_night", None, "Good night scene laga do."),
    ("party", "living_room", "Living room mein party scene on kar do."),
    ("away", None, "Hum bahar ja rahe hain, away scene chalu kar do."),
    ("dinner", None, "Dinner scene start karo."),
    ("relax", "master_bedroom", "Master bedroom mein relax scene chala do."),
]:
    add("execute_scene", scene(s, room), "hinglish", text)

# --------------------------------------------------------------- no tool call
for kind, text in [
    ("off_topic", "What's the weather in Hyderabad tomorrow?"),
    ("off_topic", "Order me a pizza."),
    ("off_topic", "Tell me a joke."),
    ("off_topic", "Who won the cricket match yesterday?"),
    ("off_topic", "What is 17 times 23?"),
    ("off_topic", "Play some music on Spotify."),
    ("off_topic", "Set an alarm for 6 AM."),
    ("off_topic", "How do I pair a new switch with the hub?"),
    ("uncovered", "Turn on the kitchen light."),
    ("uncovered", "Set the master bedroom AC to 24 degrees."),
    ("uncovered", "Switch off the living room fan right now."),
    ("uncovered", "Unlock the main door."),
    ("uncovered", "Delete the rule for the balcony light."),
    ("uncovered", "Rename the movie night scene to cinema."),
    ("uncovered", "Dim the guest room light to 40 percent now."),
]:
    cases.append({"tool": None, "args": {}, "style": "none", "kind": kind, "text": text})

# ---------------------------------------------------------------------- write
seen = set()
out = []
for c in cases:
    if c["text"] in seen:
        continue
    seen.add(c["text"])
    c = {"id": f"c{len(out) + 1:03d}", **c}
    out.append(c)
Path(__file__).with_name("dataset.jsonl").write_text("".join(json.dumps(c) + "\n" for c in out))

from collections import Counter
print(len(out), "cases")
print(Counter((c["tool"], c["style"]) for c in out))
