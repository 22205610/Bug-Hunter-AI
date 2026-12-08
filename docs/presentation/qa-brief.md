# Q&A brief

Short, accurate answers for the presenters. Each points to the document with the detail.
Numbers are from the evaluation of 2026-12-08; check [results.md](../evaluation/results.md)
for the latest before the talk.

## What it is

**What does Bug Hunter do?**
You give it a website. An AI agent opens the site in a real browser (Chromium), clicks, fills
in forms and tries unusual input, and reports bugs with severity, steps to reproduce and a
screenshot.

**What kinds of bugs?**
Five: JavaScript errors, broken links and server errors, slow pages (over 3 seconds), layout
problems (overlapping, cut-off or unreadable text, broken images) and forms that accept
clearly wrong input or crash on it.

**How is it different from normal automated tests?**
Automated tests check what a developer wrote down in advance. Bug Hunter explores without a
script, so it finds problems nobody thought to test. It does not replace tests; it adds a
tester that never gets tired.

## How it works

**How does the AI decide what to do?**
At every step it receives the page's interactive elements (buttons, links, fields, with
labels) and a screenshot, plus what it did so far and which pages and forms it has not
tried. It answers with one action as JSON: click, type, fill a form, choose an option, open
a page, go back or scroll. A loop repeats this up to the step and time limits.
([agent design](../architecture/agent-design.md))

**Does the AI decide what is a bug?**
Mostly not. Most checks are ordinary code: an error in the browser console, an HTTP error, a
load time, text drawn over other text. The AI only judges what code cannot: whether a form
should have refused the input it accepted. That keeps false alarms low.

**What if the AI answers nonsense or invents a button?**
Every answer is checked against a strict schema and against the elements on the page. An
invalid answer is sent back with the error (up to two retries), then a safe default action
is used. A run never crashes because of the AI.

**Which AI models?**
Google Gemini (online, fast, free tier) or Ollama (a model on your own computer, private,
slower). The user chooses per run; if Gemini is unavailable it can fall back to Ollama.

**Architecture in one sentence?**
A Next.js dashboard talks to a FastAPI backend; runs go through a Redis queue to a worker
that runs the agent with Playwright; results are stored in PostgreSQL and streamed live to
the dashboard over a WebSocket. Everything starts with one `docker compose up`.
([architecture](../architecture/architecture.md))

## Does it work? (evaluation)

**How did you measure it?**
On a demo shop we built with **20 planted bugs** of all five kinds. The agent ran 10 times;
each report was matched against the list of planted bugs. We compared it with a random-click
baseline using the same bug checks, to see what the AI itself adds.
([results](../evaluation/results.md))

**Results?**
- **Recall** (planted bugs found per run): **66%** for the AI against **40%** for random
  clicking.
- **Precision** (reports that were real bugs): **100%** (134 of 134), and nothing at all on the bug-free copy of the shop.
- Runs take about 3 minutes; all stayed within the 5-minute limit.

**Your target was 70% recall. Did you reach it?**
Almost: 66% (68% over the runs that completed), up from 48% before the last improvement
phase. Precision (target 70%) is met. The last fix, teaching it to add an item to the cart
before testing the cart, took that bug from 0% to 90%. Most remaining misses are sign-up
edge cases and one button the AI never clicks.

**Isn't it biased, since you built both the shop and the agent?**
That risk is real, so five of the bugs were kept out of view while building the agent
("holdout"). On those it found 76%, so the result is not only tuning. A first run on a real site it was
never tuned for (the developer's own production-planning app) exposed a false alarm in the
readability check, which was fixed. The measured test there gave 8 reports, of which 1 was a
real bug (a cut-off label); the false ones showed three faults in Bug Hunter, all fixed the
same day. So: very precise on the shop, much less on a new site, and the next work is more
real sites.

**Did all runs complete?**
9 of 10. One stopped after 11 steps because Google's free Gemini service was overloaded
("high demand"). It is counted with what it found, not hidden or re-run.

## Safety, privacy and ethics

**Can it attack or damage a site?**
It only acts like a normal visitor. It never leaves the site it was given, never uses payment
forms, never clicks "log out" or "delete account", and stops after the step and time limits.
Every run needs a recorded confirmation that you may test the site.

**But it submits forms?**
Yes, like a user would. On a live site that can create test data or send e-mails, so the
guide recommends a test copy of the site.

**What data goes to Google?**
With Gemini: page text, form labels, addresses and screenshots of the tested site. The
dashboard says so before each run. With Ollama nothing leaves the computer. Screenshots can
be deleted per run.

**What about passwords?**
A saved site login is stored encrypted. The AI never sees the password: it types a
placeholder, and the browser fills in the real password at the last moment. User passwords
of Bug Hunter itself are hashed with Argon2.

**Can a malicious site trick the AI (prompt injection)?**
It can try. The rules are enforced by code, not by the AI: the site boundary, the payment and
log-out blocks and the step limits cannot be talked away, and the AI never has the password.

## Quality of the tool itself

**How do you know Bug Hunter itself works?**
About 1,760 automated tests across all parts, 99–100% code coverage, and ten checks on every
change (tests, type checks, security scans, accessibility checks, a full end-to-end run in
Docker). ([test plan](../testing/test-plan.md))

**Is it secure?**
It was reviewed against the OWASP Top 10 (2025); security scanners run on every change.
([security review](../security/review.md))

**Is the dashboard accessible?**
Automated accessibility checks (axe-core) found no problems on 16 screens, and everything
works with the keyboard alone.

## Limits and next steps

- Tested on one built shop and one real site (precision 100% and 13%); more real sites are the
  next step.
- Recall is below the 70% target; longer multi-step flows are the main gap.
- The usability test with three new users is prepared but not yet done.
- Next steps would be: scanning on every pull request, a video of each bug, more sites.
