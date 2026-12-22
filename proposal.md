# Voice assistant: proposed approach

Status: proposal for review, December 2026.

## What we are building

One assistant for the whole platform, used from the app (push-to-talk) and later from a
standalone voice device. It should control devices, answer questions about the home (energy
usage, recent activity, motion events) and create rules by voice. The feature list will keep
growing.

## Proposal

**A small NLU model handles simple commands, and an LLM handles everything else.**

```mermaid
flowchart LR
    U[User request<br/>as text] --> NLU[NLU model]
    NLU --> C{Simple command<br/>and confident?}
    C -- yes --> X[Platform<br/>executes]
    C -- "no: hands over the text<br/>and its best guess" --> LLM[LLM with<br/>platform tools]
    LLM --> X
    X --> R[Reply to user]
    LLM -. "handled requests become<br/>new NLU training examples" .-> NLU
```

Every request goes to the NLU first. It either handles the request itself or passes it to the
LLM; it never guesses when unsure.

| | NLU fast path | LLM path |
|---|---|---|
| Handles | Simple commands, which are most of the traffic and never change shape | Rules, questions about usage and activity, follow-ups, anything the NLU is unsure about |
| Time to understand | About 0.05–0.25 s | About 1–3 s |

| Kind | Request | NLU | LLM |
|---|---|---|---|
| Simple command | "Turn off the kitchen light", "set the AC to 24", "run the movie scene" | Confident, executes | Not called |
| Vague command | "It's too hot in here" | Not confident, hands over | Works out the room and lowers the AC |
| Rule | "If the main door opens after 10 PM, turn on the porch light" | Not a simple command, hands over | Builds the rule, reads it back, saves it on "yes" |
| Rule with several conditions and actions | "On weekdays, if there's no motion in the living room for 15 minutes and it's after 11 PM, turn off the lights and the AC" | Hands over | Builds two conditions joined by AND, a weekday limit and two actions, then reads it back |
| Change to a rule | "Make it 11 instead", "also close the curtains" | Cannot know what "it" is, hands over | Remembers the conversation and edits the rule |
| Usage question | "How much power did we use last week compared to the week before?" | Hands over | Fetches both weeks from the energy API and states the difference |
| Activity question | "Who turned on the geyser this morning?" | Hands over | Looks up the activity log for that device and time |
| Motion question | "Was there any motion at the front door while we were out?" | Hands over | Asks which hours if unclear, then lists the camera's motion events |
| Two requests in one | "Turn off the bedroom lights and tell me yesterday's usage" | Hands over | Does the first, answers the second |

Over time, phrases the LLM handles often that turn out to be simple commands are added to the
NLU's training data, so more traffic moves to the fast path.

### Safeguards

- **Code checks every request** before it runs: the devices exist, the user is allowed, the
  values are in range.
- **In doubt, it asks.** If the request is unclear ("the bedroom light" in a home with three
  bedrooms) or fails a check, the assistant asks one short question instead of guessing.
- **Risky actions are read back and need a "yes".** An action is risky when a mistake is costly,
  hard to notice, or hard to undo.
- **The user can change their mind.** At the read-back, "make it 8, and remove the AC part" goes
  to the LLM, which updates the request and reads it back again. After a simple action has run,
  "no, I meant the kids' room" makes the LLM reverse it and do the right one.
- **Numbers come from platform APIs,** never from the model.

| | Examples | Why |
|---|---|---|
| **Not risky:** runs immediately | Lights, fans, AC, curtains, scenes, any question | A mistake is visible at once and fixed with one more sentence |
| **Risky:** read back first | Unlocking a door, disarming security | A mistake has a safety cost |
| | Creating, changing or deleting a rule or schedule | A wrong rule keeps firing later, when nobody is watching |
| | "Turn off everything", actions on many devices | A mistake affects the whole home |

The read-back matters because speech recognition and the model can both get a sentence wrong,
and some sentences are ambiguous to begin with:

> User: "If there's motion in the hall after 7 or the main door opens, turn on the hall light."
>
> Assistant: "I'll turn on the hall light when there is hall motion after 7 PM, or when the main
> door opens at any time. Should I save this rule?"

"After 7" could apply to both conditions or only to the motion. The read-back shows which
reading was chosen, and the user can reply "no, the door only after 7 too". Without it, a wrong
rule would be saved and would misfire for days.

## Why not the other options

| Option | Why not |
|---|---|
| NLU alone | As scope grows (rules, usage analysis, motion playback) the number of intents grows, and similar intents collide and cause false triggers. It also cannot represent rules with a variable number of conditions and actions. |
| Fine-tuned small model | We have no user conversation data to train on yet. It can be revisited once the assistant is live and has logged real requests. |
| Language model on the hub | Needs extra hardware in every home (4–8 GB RAM), which adds cost per customer and development effort, and it still takes an estimated 10–30 s per request. |

## Latency and compute

Time to understand the request, after speech-to-text. Speech and network add about 0.4–1.2 s to
every voice turn in all cases. The figures are from public benchmarks and vendor posts, not from
our own measurements.

| Approach | Understanding step | Compute we run |
|---|---|---|
| NLU (Rasa) | 0.05–0.25 s | One CPU server, about 0.5–0.7 GB RAM |
| Hosted LLM with tools | 0.3–0.8 s to first token; 1–3 s with one tool call | A small service only |
| Self-hosted 8B model | 0.2–0.8 s idle; up to about 2.5 s to first token under load | At least one 24 GB GPU |
| Fine-tuned small model | 0.2–0.6 s (estimate) | One GPU, plus training runs |
| Small model on a Pi 5 hub | 10–30 s (estimate) | 4–8 GB RAM on every hub |

## Decisions needed

1. **Hosted or self-hosted LLM.** A hosted model needs almost no compute of ours but sends
   transcripts and some home data to a third party. Self-hosting keeps the data with us and needs
   at least one GPU.
2. **Where the NLU runs.** On the hub it would work without internet, but a Rasa-sized model uses
   0.5–0.7 GB of RAM and the Pi 3 hubs in production have 1 GB in total. The options are a much
   lighter model on the hub, Pi 5 hubs only, or running it in the cloud next to the LLM.
3. **Which rules engine voice creates rules in.** The core automation engine supports only one
   rule template today, so rules by voice depend on that work.

## Plan

1. Text only: device control, scenes and activity queries, with a test set of real phrases
   (including Hindi-English and Telugu-English mixing).
2. Push-to-talk in the app.
3. Rules by voice.
4. Energy insights, then the standalone device.
5. Consider fine-tuning a small model once there is enough logged data.

More detail: [approaches.md](approaches.md), [latency-compute-comparison.md](latency-compute-comparison.md).
