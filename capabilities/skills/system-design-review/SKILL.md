---
name: system-design-review
description: Review a system design or diagnose slowness, duplicate work, outages or exhausted quotas (ช้า งานซ้ำ ล่ม โควตาเต็ม) — trace one request end to end, measure before proposing, pick the smallest fix. Not for small edits.
---

# System design review

One shared method for Lead, backend, devops, QA and reviewer, so everyone judges "fixed" by the
same evidence. Use it when designing a system or when the symptom is slow responses, duplicated
work, an outage, or a quota that keeps running out.

Do not use it for a typo, a label, a style change or any edit that leaves the data flow alone.
Those need no architecture review and no new infrastructure.

## 1. Trace one request

Follow a single request or job from where it starts to the result the user sees.

- Name each hop with the file and function you actually opened. A hop you did not read is a
  guess; mark it as one.
- At each hop note what happens on failure: is it retried, by whom, how many times, after how long.
- Mark every hop where a retry could produce the effect twice (a second charge, a second message,
  a second row). Those are the duplicate-work candidates.

## 2. Separate what is measured from what is assumed

Write four short lists before proposing anything:

- **Measured:** numbers you read from logs, metrics or a run, with where they came from.
- **Target:** the number that would count as fixed, and who set it.
- **Assumed:** what you believe but did not measure.
- **Missing:** what nobody has measured yet.

If the bottleneck is still unknown, the output of this review is what to measure first, not a
design. Useful first measurements: p95 latency per hop, age of the oldest queued job, provider
calls per successful job, error rate by status code.

## 3. Choose only the concepts the evidence calls for

| Symptom in the evidence | Concepts to consider |
|---|---|
| A resource is saturated, or load piles onto one instance | Scaling, Load Balancer |
| The same data is read again and again, or files load slowly from origin | Cache, CDN |
| Reads overload the database, recovery is needed when the primary dies, or data outgrows one machine | Replication, Failover, Sharding |
| Slow work blocks the main request, a downstream service hangs, or several jobs fight over one quota | Message Queue, Circuit Breaker, Rate Limiter |

For each concept you keep:

- Say how the current system already handles the problem, and why that is not enough.
- Propose the smallest change that meets the target. A setting, an index or a timeout comes
  before a new service.
- State its cost, its risk, and the condition under which you would roll it back.

Drop every concept the evidence does not point to. A review that lists all ten has not chosen.

## 4. Hand over acceptance criteria

Lead passes each role criteria it can check with a number or an observable result.

- Keep "tested and saw X" apart from "plan to test X". Only the first is a result.
- If the user asked for a review only, stop at findings and proposals. Do not start building.

### Example: a provider returns HTTP 429 to job A

Criteria that can be checked:

- A does not retry before the wait time the provider gave has passed. Read the retry timestamps.
- Job B, which uses a separate quota, keeps making progress while A waits.
- After A recovers, its effect exists exactly once. Count the rows, messages or charges.

## Report shape

1. The traced path, hop by hop, with file and function.
2. Measured / Target / Assumed / Missing.
3. Findings, each tied to a hop and to evidence.
4. Proposals: smallest option first, with cost, risk and rollback condition.
5. Acceptance criteria per role, and which of them were actually run.
