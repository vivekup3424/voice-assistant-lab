# Voice assistant: POCs needed before we commit

Status: plan for review, December 2026. Companion to [proposal.md](proposal.md).

The proposal (a small NLU model for simple commands, an LLM for everything else) rests on
assumptions we have not tested. Every latency and compute figure in it comes from public
sources, not from our system. These POCs test each assumption cheaply, and each one ends in a
decision.

The pass targets below are proposed starting points and need agreement before the work starts.

## Summary

| # | POC | Question it answers | Decision it unlocks |
|---|---|---|---|
| 0 | Test set | What do our users actually say? | Needed by every other POC |
| 1 | NLU fast path | Can a small NLU model handle simple commands without false triggers? | Whether the fast path is worth having |
| 2 | NLU on the hub | Does the NLU model fit on a Pi 3 or Pi 5 hub? | Where the NLU runs: hub or cloud |
| 3 | LLM with tools | Can an LLM control devices and answer questions through our APIs? | Hosted or self-hosted LLM |
| 4 | Rules by voice | Can an LLM turn a spoken rule into a correct, valid rule? | Whether rules by voice is feasible, and in which engine |
| 5 | Speech to text | Is the transcript good enough for Indian English, mixed languages and our room names? | Which speech-to-text service |
| 6 | End to end | How long does a full voice turn take, and what does it cost? | Go or no-go on the whole approach |

Order: 0 first. Then 1, 3 and 5 can run in parallel. 2 follows 1, 4 follows 3, and 6 comes last.

```mermaid
flowchart LR
    P0[0. Test set] --> P1[1. NLU fast path]
    P0 --> P3[3. LLM with tools]
    P0 --> P5[5. Speech to text]
    P1 --> P2[2. NLU on the hub]
    P3 --> P4[4. Rules by voice]
    P2 --> P6[6. End to end]
    P4 --> P6
    P5 --> P6
```

## 0. Test set

Without a fixed set of phrases, no two POCs can be compared.

- **Build:** about 300 phrases with the expected result for each, written by people outside the
  team where possible. Cover every kind in the proposal's example table: simple commands, vague
  commands, rules, rule changes, usage, activity and motion questions, two requests in one.
- **Must include:** Hindi-English and Telugu-English mixing, real room and device names from a
  few homes, and at least 50 "should not trigger" phrases (questions that sound like commands,
  out-of-scope requests).
- **Also record** about 100 of them as audio, from several speakers, with normal home background
  noise. POC 5 needs these.
- **Done when:** the set is reviewed and frozen. It is extended later, never edited to make a
  result look better.

## 1. NLU fast path

- **Assumption tested:** a small NLU model recognises simple commands reliably, and knows when
  to hand over instead of guessing.
- **Build:** an NLU model trained on a narrow set of intents (on/off, set a value, run a scene).
  The earlier Rasa work can be the starting point.
- **Measure on the test set:** accuracy on simple commands, the share of traffic it handles
  itself, and the false-trigger rate: how often it executes something for a phrase it should
  have handed over.
- **Proposed pass target:** false triggers under 1%, with at least 60% of simple commands
  handled on the fast path.
- **If it fails:** send everything to the LLM and drop the fast path. The assistant still works,
  only slower and at a higher cost per request.

## 2. NLU on the hub

- **Assumption tested:** the NLU model can run on the hub next to the existing services.
- **Build:** the model from POC 1, running on a Pi 3 and a Pi 5 hub with the normal platform
  load.
- **Measure:** memory used, CPU during a request, response time, and whether any existing
  service slows down or restarts.
- **Proposed pass target:** under 150 MB of memory on a Pi 3 and a response under 0.5 s, with no
  effect on existing services. A standard Rasa model at 0.5–0.7 GB will not meet this on a 1 GB
  Pi 3, so this POC also has to try a much lighter model.
- **If it fails:** run the NLU in the cloud next to the LLM. Simple commands then need internet,
  which is already true for the LLM path.

## 3. LLM with tools

- **Assumption tested:** an LLM can pick the right platform API, with the right device and room,
  from a natural sentence.
- **Build:** a text-only service with five or six tools: find a device or room by name, control
  a device, run a scene, get activity, get motion events, get energy usage. It runs against one
  or two real test homes.
- **Compare:** one hosted model and one self-hosted 8B model on the same test set.
- **Measure:** correct tool and correct arguments, correct handling of unclear requests (it asks
  instead of guessing), time per request, and tokens per request.
- **Key design point to prove:** a full home's data is far too large to put in the prompt, so
  the model must find devices through a lookup tool. This is the part most likely to need
  rework.
- **Proposed pass target:** at least 90% of requests end in the right action or answer, and no
  wrong action is taken on a "should not trigger" phrase.
- **If it fails:** try a larger model, improve the tool descriptions and the lookup tool, and
  only then reconsider the approach. If only the self-hosted model fails, the hosted-or-not
  decision is made for us.

## 4. Rules by voice

- **Assumption tested:** an LLM can turn a spoken rule into a correct rule, including several
  conditions joined by AND/OR and several actions, and can edit it afterwards.
- **Build:** a strict rule format, the LLM producing a draft in that format, code that validates
  the draft, and a read-back sentence generated from the draft. Saving into a real engine is not
  required for the POC.
- **Measure:** share of drafts that are valid, share that match the intended rule, whether the
  read-back makes a wrong draft obvious to a non-technical listener, and whether edits ("make it
  11", "remove the AC part") change only what was asked.
- **Proposed pass target:** at least 85% correct on the first draft, and at least 95% correct
  after one correction from the user.
- **Depends on:** the decision on which rules engine to target. The core automation engine
  supports one rule template today, so this POC also lists what the engine must support before
  voice rules can ship.
- **If it fails:** fall back to a guided conversation ("what should trigger it?", "any other
  condition?"), which is slower but reliable, or keep rule creation in the app.

## 5. Speech to text

- **Assumption tested:** the transcript is accurate enough for our users. If it is not, nothing
  after it can work, whichever model we choose.
- **Build:** nothing new. Run the recorded phrases from POC 0 through two or three
  speech-to-text services.
- **Measure:** word error rate, and separately the error rate on room names, device names and
  numbers, since those are what break a command. Also the time to a final transcript.
- **Proposed pass target:** names and numbers correct in at least 95% of phrases.
- **If it fails:** give the service our room and device names as hints where it supports that,
  or correct names after transcription by matching against the home's device list.

## 6. End to end

- **Assumption tested:** the whole chain is fast enough to feel like a conversation, and
  affordable at our scale.
- **Build:** POCs 1, 3 and 5 joined together behind a push-to-talk button in a test build of the
  app, with spoken or text replies.
- **Measure:** time from the end of speech to the start of the reply, split by fast path and LLM
  path, at the median and for the slowest 5% of requests. Cost per request, multiplied out to
  3K homes today and 15K later at an assumed number of requests per home per day.
- **Proposed pass target:** simple commands answered within 1.5 s and LLM requests within 4 s at
  the median.
- **If it fails:** the measurements show which stage is slow, and that stage is what gets
  replaced.

## What we will know at the end

- Whether the NLU fast path earns its place, and whether it runs on the hub or in the cloud.
- Hosted or self-hosted LLM, backed by accuracy, latency and cost on our own phrases.
- Whether rules by voice is ready, and what the rules engine needs first.
- Which speech-to-text service to use.
- Real latency and cost figures to replace the public ones in the proposal.

## Not covered by these POCs

- The standalone voice device (wake word, far-field microphones, noise).
- Per-device energy usage and "savings", which need platform data that does not exist yet.
- Permissions for a shared device that several people speak to.
- Working without internet, beyond what POC 2 shows for simple commands.
