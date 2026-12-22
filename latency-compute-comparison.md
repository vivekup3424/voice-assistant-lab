# Voice assistant: latency and compute by approach

Status: exploration notes, December 2026. No decision has been made.

The figures are indicative. They come from vendor posts, forum reports and small public
benchmarks, and rows marked "estimate" are our own reasoning. Nothing here was measured on our
system. Detail and sources: [approaches.md](approaches.md).

## Comparison

"Understanding step" is the time from having the text of what the user said to knowing what to
do. It excludes speech-to-text, text-to-speech and network time, which add roughly 0.4–1.2 s to
every voice turn whichever approach is used.

| Approach | Understanding step | Compute we run |
|---|---|---|
| NLU (Rasa) | 0.05–0.25 s | One CPU server, about 0.5–0.7 GB RAM |
| Hosted LLM with tools | 0.3–0.8 s to first token; 1–3 s with one tool call | A small service only |
| Self-hosted 8B model | 0.2–0.8 s idle; up to about 2.5 s to first token under load | At least one 24 GB GPU |
| Fine-tuned small model | 0.2–0.6 s (estimate) | One GPU, plus training runs |
| Small model on a Pi 5 hub | 10–30 s (estimate) | 4–8 GB RAM on every hub |

### Latency of the understanding step

Each `█` is about 0.25 s, drawn to the upper end of the range.

```
NLU (Rasa)                 █                      0.05–0.25 s
Fine-tuned small model     ██▌                    0.2–0.6 s (estimate)
Self-hosted 8B, idle       ███                    0.2–0.8 s
Hosted LLM, first token    ███                    0.3–0.8 s
Self-hosted 8B, under load ██████████             up to ~2.5 s
Hosted LLM, one tool call  ████████████           1–3 s
Small model on a Pi 5 hub  ████████████████████▶  10–30 s (off the scale)
```

## Pros and cons of each approach

### NLU (Rasa)

A classifier maps each sentence to one intent plus a flat list of entities.

| Pros | Cons |
|---|---|
| Fastest of all, and the response time is steady | Output is flat, so nested rules (AND/OR, several actions) don't fit |
| Cheapest to run: one CPU server, no GPU | Every new feature needs new intents, example phrases and retraining |
| Predictable: the same phrase gives the same result | Similar intents start colliding as the count grows |
| Data stays on our servers | Always picks some intent, so out-of-scope phrases become false positives |
| Could run on the hub for offline control | Each language mix (Hindi-English, Telugu-English) needs its own examples |
| | Follow-ups and corrections must be scripted one by one |

Best for: "turn off the kitchen light", "set bedroom AC to 24", "run the movie scene".

### Hosted LLM with tools

A hosted model reads the request and calls our platform APIs as tools.

| Pros | Cons |
|---|---|
| Handles nested rules, follow-ups, corrections and mixed languages without training | Transcripts and some home data leave our infrastructure |
| A new feature is mostly a new tool definition | Per-request cost that grows with usage |
| Can ask a clarifying question when a request is ambiguous | Slower than NLU, and each tool call adds a round trip |
| Almost no compute of our own to run | Needs internet; nothing works offline |
| Gets better as the provider releases new models | Can misread a request or pick the wrong tool, so results must be validated by code |
| | Depends on a vendor's uptime, pricing and model changes |

Best for: "if there's motion in the hall after 7 or the main door opens, set the hall light to
40%", "which device used the most power last week?", "same rule for the kids' room, weekends
only".

### Self-hosted 8B model

An open model with tool calling, running on our own GPU.

| Pros | Cons |
|---|---|
| Data stays with us | We buy or rent the GPU and run it: scaling, updates, monitoring |
| Fixed cost that doesn't grow per request | Latency climbs sharply under concurrent load |
| Quick when idle, comparable to a hosted model | Weaker than large hosted models on nested rules and tool selection |
| No vendor dependency; we choose when the model changes | Cost is paid even when traffic is low |
| | Capacity must be planned for peak hours (evenings) |
| | Still needs internet from the home to our cloud |

Best for: the same requests as the hosted LLM, when home data must not go to a third party.

### Fine-tuned small model

A small model trained on our own logged conversations to produce our tool calls directly.

| Pros | Cons |
|---|---|
| Fast and cheap per request once trained | Needs a large set of real, labelled conversations, which we don't have yet |
| Learns our vocabulary: room names, device types, how our users phrase things | Each new feature means new data and another training run |
| Short prompts, because the tool formats are learned | Handles requests outside its training poorly |
| Data stays with us | Needs training and evaluation skills in the team |
| | Still needs a GPU to serve |
| | The latency figure is our estimate, not a measurement |

Best for: a later cost and speed optimisation of the high-volume requests, once another approach
has been live long enough to produce training data.

### Small model on a Pi 5 hub

A 3B–4B model running on the hub itself.

| Pros | Cons |
|---|---|
| Works without internet | 10–30 s per request is too slow for voice |
| Nothing leaves the home | Needs 4–8 GB RAM on every hub; impossible on the Pi 3 hubs in production |
| No cloud cost per request | Competes for memory and CPU with the hub's real work |
| | Small models are weak at tool calling and nested rules |
| | A model update is a multi-GB rollout to the whole fleet |
| | No public benchmark of tool calling on a Pi; the latency figure is our estimate |

Best for: an experiment only. For offline control, NLU on the hub is the realistic option.

## Summary

| | NLU (Rasa) | Hosted LLM | Self-hosted 8B | Fine-tuned small | Pi 5 hub |
|---|---|---|---|---|---|
| Speed | Best | Good | Good when idle | Good | Unusable |
| Our compute | Very low | Lowest | High | Medium | High, on every hub |
| Nested rules | Poor | Best | Fair | Fair, if trained for it | Poor |
| Adding a feature | Retrain | New tool | New tool | Retrain | New tool |
| Data stays with us | Yes | No | Yes | Yes | Yes |
| Works offline | Possible | No | No | No | Yes |

The ratings in this table are judgement, not measurement.
