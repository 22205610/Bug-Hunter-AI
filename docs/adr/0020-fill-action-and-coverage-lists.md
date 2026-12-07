# 0020: A "fill" action, real form submission and coverage lists in the prompt

**Status:** Accepted, 2026-12-07

## Context
The Phase 7 evaluation (Gemini, 10 runs on the demo shop, commit f9177b2) reached a recall of
48 % (holdout 42 %), below NFR-19 (≥ 70 %); precision was 99 %. The traces show why:

- The agent filled forms one field per step with valid values (four steps for a four-field
  form), then moved on. Few edge-case submissions were made in a 30-step run.
- `type` with `submit` pressed Enter. In a `textarea` Enter adds a line and does not send the
  form, so the contact form was never submitted: CON-4 (a holdout bug) was found in 0 of 10
  runs and VAL-3 in 2.
- Some pages and forms were never reached (a product page linked from one place only, the
  newsletter form, the cart coupon and quantity).
- The one false positive was the logic judge calling escaped text "reflected XSS".

Options considered: tune the prompt for the demo shop (rejected: risk R-13, the holdout bugs
would no longer measure anything); a scripted form-filler outside the LLM (rejected: it would
choose the values, which is the model's job and the point of the tool); the changes below,
which are generic to any site.

## Decision
- **`fill` action** (action schema): 1–20 `{element_id, value}` pairs of one form and `submit`
  (default true). Semantic checks: each field exists, once, enabled; a select value is one of
  its options; a check box or radio takes "true"/"false"; all fields are in one form; `submit`
  needs a form. Each field passes the same guardrails as a `type` (deny-list, payment forms,
  login placeholders, ADR 0017). `LONG_TEXT` is expanded in every field.
- **Prompt v2** (`PROMPT_VERSION = "2"`): test a form with one `fill`: first all fields valid,
  then exactly one field with an edge case and the others valid, so the logic judge and the
  report can name the field that caused a bug. `type` stays for single fields (search boxes).
- **Real submission.** `type` with `submit` and `fill` click the form's submit button, or call
  `form.requestSubmit()` when it has none; Enter is pressed only for a field outside a form.
- **Coverage lists in the step prompt:** pages linked anywhere in the run but not visited yet
  (up to 15, deny-listed pages left out) and forms not yet sent with an edge case (up to 8),
  named by their field labels: first those sent only with valid values, then those never
  sent. A form that appears on many pages (one template) is listed once. In a 5-run check the
  model sent each form once with valid values and moved on; a "submitted" list alone hid
  those forms.
- **Refused steps and empty pages (prompt v3):** when the browser or the page refuses a
  submitted value, the step's history line says so ("not sent: 'Quantity': …"). A form the
  browser stopped is not counted as sent. The system prompt asks for a valid value first even
  in one-field forms and says that an empty page (cart, orders, results) has to be filled
  before it can be tested. The final evaluation showed why: every run tried `-1` in the
  product quantity, the browser refused it, and the cart (CON-3, VAL-2) stayed empty.
- **Input classes:** the words that mark a numeric field ("age", "count", …) must be whole
  words. "Message" had matched "age", so every message was classed as a non-numeric edge
  case.
- **Judge limit:** logic-judge findings that claim injection or XSS, or that blame script-like
  or SQL-like input, are dropped. A text-only judge cannot tell escaped markup from markup that
  ran; a console error or a crash still reports such input deterministically.
- **Reports:** a `fill` step reads "Fill in 'Name' with 'Ada', 'Email' with '…', then submit
  the form"; the step record stores the field labels (`field_labels`).

## Consequences
- One step tests a whole form, so a 30-step run makes several edge-case submissions.
- Runs with prompt v1 and v2 are not comparable step by step; the stored `PROMPT_VERSION` keeps
  them apart in the evaluation.
- Injection bugs that show only in page text are no longer reported by the judge. Bug Hunter
  is not a security scanner (SRS scope); this keeps precision.
- A `fill` that changes many fields at once makes a bug's cause less exact than one `type`; the
  prompt's "one edge case at a time" rule and the blamed-field logic keep it attributable.
