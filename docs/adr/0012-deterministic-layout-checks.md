# 0012: Deterministic layout checks; the LLM visual judge is opt-in

**Status:** Accepted, 2026-12-05 (applies [0008](0008-deterministic-detectors-first.md) to visual bugs)

## Context
FR-22 asks for visual problems "when enabled": overlapping or cut-off elements, broken images
and unreadable text. The first design used only a vision LLM judging each new screenshot.
In the first real run (gemma3:4b through Ollama, 15 steps on the demo shop) the judge reported
"overlapping text" on four of the five pages it saw. One was right (the planted VIS-1); the
three others were checked against the screenshots and are not real. Each judge call also
cost about 14 s on the development laptop.

Most visual defects in the requirement can be measured in the page instead of guessed from
pixels: the browser knows where every text line is drawn, whether an image loaded, whether
text overflows its box and which colours it uses.

## Decision
- A **LayoutDetector** runs `browser/layout.js` during Observe on each new page state and
  reports: images that loaded but have nothing to draw; text whose line boxes overlap the
  text of an unrelated element by more than 25%; text cut off by `overflow: hidden/clip` or
  an ellipsis; text with a contrast below 1.3:1 against its background. Elements of 2 px or
  less (the screen-reader-only pattern) and text over background images are skipped.
- The **LLM visual judge is opt-in** (`visual_judge`, CLI `--visual-judge`), as FR-22 says.
  The logic judge (FR-23) stays on by default; `--no-judges` turns both off.

## Consequences
- On the demo shop the checks find all four planted visual bugs (VIS-1 to VIS-4, including
  the holdout) and report nothing on any page of the clean shop; both are automated tests.
- These checks were written after the planted bugs were known, so they carry the bias of
  risk R-13. They are generic checks of the kind accessibility and layout linters run, and
  the external practice site in Phase 8 tests them on pages we did not write.
- Defects that need judgement (misaligned grids, ugly but legible layouts) are only found
  with the visual judge, i.e. with a stronger vision model such as Gemini.
- Runs are faster: no image judging by default.
