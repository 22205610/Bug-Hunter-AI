# 0013: The page's own rejection overrules the logic judge

**Status:** Accepted, 2026-12-06 (applies [0008](0008-deterministic-detectors-first.md) to validation bugs)

## Context
FR-23 asks for inputs that are accepted although they are invalid. Server crashes after an
edge-case input are found without an LLM. Whether an input was *accepted* is decided by the
logic judge, which reads the page after the submission.

In the first evaluation (3 runs of 30 steps, gemma3:4b) all three AI false positives came
from the logic judge. Reproducing them in a browser showed two causes:

- **The model misread an error message.** On the buggy shop's sign-up and checkout pages the
  server rejected an empty name and showed "Please enter your name.", yet the judge reported
  the empty name as accepted. The prompt already says that an error message is correct
  behaviour.
- **The rejection was invisible.** The clean shop's quantity field has `min=1`, so the browser
  refused to send -1. That message is a browser bubble, not page text, so the judge saw no
  error and reported the negative quantity as accepted. One of these false alarms happened
  on the clean shop.

## Decision
Before asking the judge, the ValidationDetector checks each edge-case input for evidence
that the page rejected it. An input counts as rejected when its field is still on the page
after the submission and either:

- **the browser marks the field invalid.** Observe records `validationMessage` as
  `Element.invalid` when a field breaks its HTML constraints in a form without `novalidate`.
  The browser does not submit such a form. Or:
- **a visible error-like message names the field.** The message contains an error cue
  ("please", "must", "invalid", "not", …) and shares a word with the field's label.

Rejected inputs are not sent to the judge. If every edge case was rejected, the judge is not
called at all. A judge claim about a rejected field is dropped.

## Consequences
- The three observed false positives cannot recur. Each is a regression test on the real
  demo pages (`tests/test_validation_pages.py`).
- Fewer judge calls: a blocked or rejected form costs no LLM time.
- Not every case is caught:
  - The error cues are English. On a site in another language, the message rule does not
    apply and the judge decides as before.
  - A form that shows an error for one field and still accepts another invalid field is
    handled per field: only the field the message names is excused.
- A form that is replaced by another page counts as possibly accepted: the field is gone.
  So planted bugs where invalid input is accepted, such as VAL-4 (a welcome page despite
  mismatched passwords), still reach the judge. This is also tested.
