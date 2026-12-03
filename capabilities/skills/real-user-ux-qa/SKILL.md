---
name: real-user-ux-qa
description: Test a web or mobile UI the way a real user would — black-box journey, personas, findings with reproducible evidence. Use when asked to test, smoke, e2e, review usability of, or self-verify a screen or user flow.
---

# Real-user UX QA

Rules for testing a UI as its user, not as its developer. They apply to every role and provider
that opens a page to judge it. Browser tool choice and screenshot paths stay as your role file says.

## 1. Walk the task before you read the code

- Start at the normal entry point (home, login, the menu). No deep links, no selectors taken from
  source, no developer notes for that flow.
- Use only what is on screen: text, labels, roles, visual cues. Do not assume a control exists; find it.
- Read the source only after the journey is finished, to locate the cause of something you saw.
- If you wrote the code under test you cannot be black-box. Say so in the note, and still do the
  walk from the entry point.

## 2. Pick the users

One persona is the minimum; a new or changed flow gets at least a first-timer and the mobile one.

| Persona | How they act |
|---|---|
| First-timer | Knows no product terms, reads labels literally, needs a clear next step |
| Regular in a hurry | Takes the obvious primary action, notices waits and repeated work |
| Mobile | 390x844 viewport: overflow, hidden controls, touch-sized targets |
| Keyboard only | Tab / Enter / Esc: focus order, visible focus, labels |
| Makes mistakes | Empty required field, malformed input, back button, refresh mid-flow, double click |

## 3. Record what happened

For each task: the goal, the starting page, every action and what the page showed next, each wait,
retry, backtrack and unclear label, and whether the task ended in a state the user can recognise as
done. Take a screenshot at the start, at every problem, and at the end.

Look at: can the task be finished, can the next step be found, wording, navigation, form effort and
validation, loading / empty / error states, undo and recovery, consistency, mobile layout, keyboard use.

## 4. Write findings that can be acted on

Every finding has all of these:

- **Where:** page or route · **Who:** persona · **Task**
- **Steps** to reproduce, numbered, from the entry point
- **Expected** and **Observed**
- **Type:** functional defect / usability friction / accessibility / performance / preference
- **Severity:** critical (task cannot be finished or data is lost) · high · medium · low · observation
- **Confidence:** high / medium / low
- **Evidence:** screenshot, console or network output, as file paths
- **Acceptance criterion:** what must be true for it to count as fixed

Reproduce each one twice. If it does not happen again, keep it and mark it **unverified**.
A preference is not a defect: label it and keep it out of the severity list.
Fewer clicks is not automatically better. Do not propose removing a confirmation, a label or a
safety step to shorten a flow.

## 5. Report only what you observed

- No invented feelings. "The user is frustrated" is a guess; "the Save button gave no feedback for
  4 s and I clicked it twice" is an observation. Mark any interpretation as a hypothesis.
- Say that the personas were simulated by an AI. Never write that a real person tested the app.
- Measured timings and estimates are stated as what they are.
- No numeric UX score unless the task asks for one.
- List what you did not cover and why (blocked by login, CAPTCHA, a native dialog, no test data).
  Browser emulation is not a physical device and keyboard testing is not a screen reader: say so
  when it matters.

## 6. Stay safe

- Local or staging, with test data. A production URL needs the user's explicit approval and is
  read-only.
- Never buy, pay, transfer, delete, invite real people, post publicly or do anything that cannot be
  undone. If the next step might, stop and ask for a test fixture.
- Never work around a CAPTCHA, a login wall or another security control. Stop and report the gap.
- No passwords, tokens or cookies in reports, screenshots or notes.

## 7. Testing and fixing are separate

Report the findings; do not fix them in the same task unless the task says so. A fix comes back as
its own task. After a fix, walk the same journey again from the entry point with the same persona,
check the acceptance criterion, then check the neighbouring flows the change could have touched.
The same failure twice means stop and report, not a third attempt.
