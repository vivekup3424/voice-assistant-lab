# Voice assistant: approaches, trade-offs, compute and latency

Status: exploration notes, December 2026. No decision has been made.

The assistant has to do three kinds of work, and they stress a model differently:

| Kind of request | Example | What it needs |
|---|---|---|
| **Direct control** | "Turn off the kitchen light" | Speed, exact device matching |
| **Questions about the home** | "What did the AC consume last week?" | Correct lookups, numbers from data |
| **Structured creation** | "If there is motion in the hall after 7, or the main door opens, set the hall light to 40%" | Building a nested rule, follow-up edits, confirmation |

The feature list is open-ended, so the cost of adding a new capability matters as much as today's accuracy.

Every approach below sits in the same place in the pipeline. Only the middle box changes:

```mermaid
flowchart LR
    A[App mic or<br/>standalone device] -->|audio| B[Speech to text]
    B -->|text| C{{Understanding<br/>the approach chosen}}
    C -->|action or query| D[Platform APIs<br/>devices, scenes, rules, activity, energy]
    D -->|result| C
    C -->|reply text| E[Text to speech<br/>optional]
```

---

## 1. The approaches in detail

### A. Classic NLU (Rasa style: intents, entities, forms)

**How it works.** A small classifier maps each sentence to one intent from a fixed list ("turn_on_device") and pulls out entities (device = light, room = kitchen). Hand-written code then runs the action. Multi-turn conversations are scripted as stories or forms.

**Good at**
- Short, fixed-shape commands. Very fast and cheap, and it runs on a CPU.
- Predictable: the same sentence always gives the same result.
- A guided, question-by-question flow ("What should trigger it?" then "Any other condition?").

**Weak at**
- **Structure.** The output is one intent plus a flat list of entities. A rule is a tree, so AND/OR nesting and "which value belongs to which device" are lost.
- **Scope growth.** Every new feature needs new intents, example phrases and dialogue flows, then retraining.
- **Intent collision.** With many similar intents ("show energy usage", "show device usage", "show activity") the classifier confuses them, often with high confidence. That is a false positive that then gets executed.
- **Language mixing.** Each intent needs examples in English, Hindi-English and Telugu-English.
- Exclusions ("everything except the fan"), negation with duration, two requests in one sentence, edits to an earlier answer.

**Suited to:** "Turn off the kitchen light", "Run the movie scene", "Set bedroom AC to 24".
**Not suited to:** the nested rule above, "same rule for the kids' room but only on weekends", "is the geyser costing me a lot?"

### B. Hosted LLM with tool calling

**How it works.** A large language model in the cloud receives the text and a list of tools (functions) it may call, such as `control_device`, `get_activity`, `draft_rule`. It decides which tools to call and with what arguments. Our code runs the tool and returns the result, and the model writes the reply.

**Good at**
- Open-ended and mixed-language phrasing without training data.
- Nested structures: it can fill a rule schema with AND/OR groups directly.
- Follow-ups and corrections ("actually make it 8, and remove the AC part").
- Recognising ambiguity and asking, instead of guessing.
- Adding a feature is mostly adding a tool definition.

**Weak at**
- Slower than NLU, and each tool call adds another model round trip.
- Cost per request, and dependence on a provider and on internet.
- Home data and transcripts leave our infrastructure.
- It can still misread a request, so code must validate every action and rules need a read-back and confirmation.

**Suited to:** rule creation and editing, "what happened at home while I was away?", "turn off the lights and tell me yesterday's usage".
**Not suited to:** anything that must work offline.

### C. Self-hosted open model with tool calling

**How it works.** The same design as B, but the model is an open one (roughly 7B to 30B parameters) running on our own GPU servers.

**Good at**
- Data stays inside our infrastructure.
- Cost is fixed per GPU, not per request, which helps at high volume.

**Weak at**
- Tool-calling and nested-structure accuracy is lower than the best hosted models, more so in mixed languages.
- We operate GPUs: capacity planning, scaling, upgrades, failover.
- Response time degrades under concurrent load unless capacity is sized for peaks.

**Suited to:** the same requests as B when data cannot go to a hosted provider.

### D. Fine-tuned small model

**How it works.** Take a small open model (roughly 1B to 4B parameters) and train it further on our own examples: user phrase in, tool call or rule JSON out.

**Good at**
- Fast and cheap per request once trained.
- Can be very accurate on the request shapes it was trained on.

**Weak at**
- It needs thousands of good examples, which we do not have until an assistant is already in use.
- Every new feature means new training data and a retrain, the same scope problem as NLU in a milder form.
- Weaker on phrasing or structures outside the training set.

**Suited to:** a later optimisation, once approach B or C has produced logged conversations to train on.
**Not suited to:** the first version.

### E. Small model with RAG

**How it works.** RAG (retrieval-augmented generation) searches a document store for passages related to the question and pastes them into the prompt.

**Good at**
- Questions answered by text: product manuals, "how do I pair a new switch?", help articles.

**Weak at**
- Home data is not text to search. "What did the AC consume last week?" needs an exact lookup with a room, a device and a date range. Similarity search returns approximately related passages, which is the wrong tool for numbers.
- It adds a retrieval step and a store to maintain.

**Suited to:** a help and how-to tool inside approach B or C.
**Not suited to:** device control, stats or rules. It is an add-on, not a core approach.

### F. MCP for the tools

MCP (Model Context Protocol) is a standard way to expose tools to a model. It is a packaging choice, not an approach: the same tools can be called directly by our own service or served over MCP. Define the tools once, and add an MCP wrapper if outside assistants should use them.

### G. Small model on the hub

**How it works.** Run a small model on the Raspberry Pi in the home.

**Good at**
- Works without internet, and data never leaves the home.

**Weak at**
- Not possible on a Pi 3 with 1 GB of RAM. On a Pi 5, published tests show a few tokens per second, so one tool call takes many seconds.
- It competes with the hub's real job for memory and CPU.

**Suited to:** an experiment on Pi 5 only. For offline basic control, a tiny NLU on the hub is the realistic option.

### H. Speech-to-speech model

**How it works.** One hosted model takes audio in and produces audio out, with no separate speech-to-text and text-to-speech steps.

**Good at**
- The most natural conversation: low delay, interruptions handled.

**Weak at**
- No text transcript in the middle to validate or audit as easily.
- Cost can climb on long sessions, and the in-app "press mic, text goes to the model" interface does not need it.

**Suited to:** the standalone voice product, later.

### I. Hybrid: NLU fast path plus LLM (recommended)

**How it works.** A narrow fast path handles a handful of unambiguous command shapes. Everything else, and anything the fast path is not confident about, goes to the LLM with tools. Code validates every action either way.

```mermaid
flowchart TD
    T[Request text] --> F{Fast path:<br/>simple, unambiguous<br/>command?}
    F -->|yes| X[Execute directly<br/>lights, fans, scenes]
    F -->|no or unsure| L[LLM with tools]
    L --> Q{Kind of request}
    Q -->|query| R[Call data tools<br/>reply with real numbers]
    Q -->|control| V[Validate against<br/>real devices]
    Q -->|rule| D[Draft rule in schema<br/>validate, read back]
    V --> K{Risky?<br/>locks, security}
    K -->|no| X
    K -->|yes| C[Ask user to confirm]
    D --> C
    C -->|confirmed| X2[Execute or save]
```

**Good at:** fast answers for the commands that make up most of the traffic, full flexibility for everything else, and cost control.
**Weak at:** two systems to maintain, and the boundary between them needs tuning so the fast path stays narrow.

---

## 2. Trade-off map

Ratings are my judgement from the points above, not measurements.

| Approach | Simple commands | Queries and stats | Nested rules | Follow-ups and edits | Mixed languages | Adding a feature | Works offline | Data stays with us |
|---|---|---|---|---|---|---|---|---|
| A. NLU (Rasa) | Strong | Fair | Weak | Weak | Weak | Costly | Yes, if on hub | Yes |
| B. Hosted LLM + tools | Strong, slower | Strong | Strong | Strong | Strong | Cheap | No | No |
| C. Self-hosted LLM + tools | Strong, slower | Good | Good | Good | Fair | Cheap | No | Yes |
| D. Fine-tuned small model | Strong | Fair | Fair | Fair | Fair | Costly | No | Yes |
| E. RAG add-on | n/a | Help content only | n/a | n/a | n/a | n/a | No | Depends |
| G. On-hub small model | Slow | Weak | Weak | Weak | Weak | Costly | Yes | Yes |
| H. Speech-to-speech | Strong | Strong | Good | Strong | Good | Cheap | No | No |
| I. Hybrid (A + B or C) | Strong, fast | Strong | Strong | Strong | Strong | Cheap | Partly | As B or C |

Which example goes where:

```mermaid
flowchart LR
    E1["Turn off the kitchen light"] --> NLU[A. NLU fast path]
    E2["Run the movie scene"] --> NLU
    E3["What did the AC use last week?"] --> LLM[B or C. LLM + tools]
    E4["If hall motion after 7 or<br/>door opens, light to 40%"] --> LLM
    E5["Actually make it 8,<br/>remove the AC part"] --> LLM
    E6["Lights off and tell me<br/>yesterday's usage"] --> LLM
    E7["How do I pair a new switch?"] --> RAG[E. RAG help tool]
    E8["Lights off, internet is down"] --> HUB[Tiny NLU on the hub]
    RAG -.->|called as a tool by| LLM
```

---

## 3. Latency

These are indicative ranges for the **understanding step only** (text in, decision out). They are built from the published figures listed under Sources plus my own estimates where marked. None were measured on our system.

```
Time for the understanding step (each block = 0.25 s)

A. NLU (Rasa), CPU             █                                0.05 - 0.25 s
D. Fine-tuned small, GPU       ██                               0.2 - 0.6 s   (estimate)
C. Self-hosted 8B, GPU, idle   ██                               0.2 - 0.8 s
C. Same, under load            ██████████                       up to ~2.5 s to first token
B. Hosted LLM, no tool call    ███                              0.3 - 0.8 s to first token
B. Hosted LLM, one tool call   ████████                         1 - 3 s
B + E. With a RAG lookup       █████████                        add ~0.1 - 0.3 s (estimate)
G. On-hub model, Pi 5          ████████████████████████████ →   10 - 30 s (estimate)
G. On-hub model, Pi 3          not possible (1 GB RAM)

I. Hybrid                      simple commands at the NLU figure,
                               everything else at the B or C figure
```

Where those come from:

- **NLU:** one production user reported about 0.24 s per call on a 4-CPU machine with a BERT featurizer; lighter pipelines are faster. There is no official benchmark.
- **Hosted LLM:** published budgets put time to first token at 250 ms typical and 600 ms at the 95th percentile, and one April 2026 benchmark measured about 820 ms for a large model. A tool call means a second model pass; one measured example added about 2.4 s.
- **Self-hosted:** 8B models on a datacenter GPU reached first token in 30 to 200 ms unloaded. On a single 24 GB A10 under concurrency, the median was 524 ms for one model and 2,569 ms for another.
- **On-hub:** 3B to 4B models on a Pi 5 ran at about 3 to 11 tokens per second. A tool-calling prompt carries a long tool list to process first, so I estimate 10 to 30 s per request. No source measured tool calling on a Pi.

**A voice turn adds fixed overhead on top**, whichever approach is used:

```
Extra time for a spoken turn (each block = 0.1 s)

Detecting end of speech        █ - ████      0.12 - 0.4 s
Speech to text finalisation    █ - ████      0.06 - 0.4 s
Network                        █             ~0.06 s
Text to speech, first audio    █ - ███       0.08 - 0.3 s
                               --------------
                               roughly 0.4 - 1.2 s
```

One published budget for a full cascaded voice turn is about 0.7 s typical and 1.6 s at the 95th percentile; an academic measurement got about 0.95 s typical. Hosted speech-to-speech models (H) are generally rated faster for the whole turn, though one open speech-to-speech model took 26.5 s in the same study.

Push-to-talk in the app skips end-of-speech detection, and a text reply skips text to speech.

---

## 4. Compute

```
Compute we would have to run ourselves (relative, 1 block = light)

A. NLU (Rasa)                  █        1 CPU server, ~0.5 - 0.7 GB RAM per model
B. Hosted LLM + tools          █        a small stateless service; the provider runs the model
E. RAG add-on                  ██       adds an embedding model and a vector store
D. Fine-tuned small model      ███      1 GPU to serve, plus GPU time to train and retrain
C. Self-hosted 8B+             ████     at least one 24 GB GPU, more for peaks and failover
G. On-hub model                █████    4 - 8 GB RAM on every hub, in every home
H. Speech-to-speech (hosted)   █        none of our own; usage-priced
```

| Approach | Hardware | Cost shape | Ops burden |
|---|---|---|---|
| A. NLU | CPU only. Forum reports of 500 to 700 MB per deployed model | Fixed, small | Low to run, high to keep trained |
| B. Hosted LLM | None of our own | Per request; grows with usage and prompt size | Low |
| C. Self-hosted | 24 GB GPU for an 8B model (16-bit weights are about 16 GB; my figure, not from a source). One RTX 4090 gave about 71 tokens/s per stream | Fixed per GPU, idle or busy | High |
| D. Fine-tuned small | Smaller GPU to serve; training runs on top | Fixed, plus retraining | High |
| E. RAG | Vector store plus embeddings | Small | Medium |
| G. On-hub | Pi 5 with 8 GB. Pi 3 cannot run it | Hardware in every home | Very high across the fleet |
| H. Speech-to-speech | None of our own | Per audio minute; can rise on long sessions | Low |

Latency and compute together:

| Approach | Latency | Our compute | Accuracy on complex requests |
|---|---|---|---|
| A. NLU | Lowest | Lowest | Lowest |
| B. Hosted LLM | Medium | Lowest | Highest |
| C. Self-hosted LLM | Medium, load-dependent | High | Good |
| D. Fine-tuned small | Low | Medium | Good inside its training, weak outside |
| G. On-hub | Highest | Highest in total | Lowest |
| I. Hybrid | Low for most requests, medium for the rest | Low (with B) or high (with C) | Highest |

---

## 5. Recommendation

Start with the hybrid (I): a narrow fast path for simple control and an LLM with tools for everything else. Use a hosted model (B) if home data and transcripts are allowed to leave our infrastructure, otherwise a self-hosted one (C). Add RAG only as a help tool. Treat fine-tuning (D) as a later cost and latency optimisation, trained on logged conversations.

Open decisions that change this:

1. Can home data and transcripts go to a hosted model?
2. Must anything work without internet?
3. Which rules engine does voice rule creation target?

---

## Sources

Latency and compute figures are from vendor posts, forum reports and small benchmarks. They are indicative only and should be replaced by our own measurements.

- [Rasa forum: NLU run time](https://forum.rasa.com/t/question-regarding-rasa-nlu-run-time/57206)
- [Rasa forum: model memory consumption](https://forum.rasa.com/t/reduce-rasa-model-memory-consumption-or-load-time/49910)
- [ElevenLabs: voice agent latency optimization](https://elevenlabs.io/blog/voice-agent-latency-optimization)
- [Hugging Face: voice agent latency playbook](https://huggingface.co/blog/dvalle08/voice-agent-latency-playbook)
- [Deepgram: voice agent architecture, STT, LLM, TTS pipeline design](https://deepgram.com/blog/voice-agent-architecture-stt-llm-tts-pipeline-design)
- [Deepgram: real-time voice AI stack](https://deepgram.com/blog/real-time-voice-ai-stack-agents-architecture-guide)
- [DEV: benchmark of five voice AI stacks](https://dev.to/kenimo49/i-benchmarked-5-voice-ai-stacks-only-2-stayed-under-300ms-2bka)
- [Stratosphere: LLM performance on the Raspberry Pi 5](https://stratospherelinuxips.readthedocs.io/en/develop/immune/research_rpi_llm_performance.html)
- [DEV: Gemma 3 on a Raspberry Pi 5](https://dev.to/kunal_d6a8fea2309e1571ee7/gemma-3-on-a-raspberry-pi-5-i-benchmarked-googles-open-model-on-a-80-computer-2026-3c0e)
- [Raspberry Pi: edge AI with LiteRT and Gemma](https://raspberrypi.com/news/mastering-edge-ai-on-raspberry-pi-with-litert-and-gemma)
- [SitePoint: Ollama vs vLLM benchmark 2026](https://www.sitepoint.com/ollama-vs-vllm-performance-benchmark-2026/)
- [TrueFoundry: vLLM benchmark](https://www.truefoundry.com/blog/vllm-benchmark)
- [E2E Networks: inference benchmarks](https://docs.e2enetworks.com/docs/tir/benchmarks/inference_benchmarks/)
- [arXiv 2603.05413: building enterprise realtime voice agents](https://arxiv.org/pdf/2603.05413)
- [LiveKit: pipeline types](https://docs.livekit.io/agents/models/pipeline-types/)
- [Deepgram: speech-to-speech vs cascade](https://deepgram.com/blog/speech-to-speech-vs-cascade-voice-agent-architecture)
