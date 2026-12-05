# User Stories: Bug Hunter

Each story uses the format *As a … I want … so that …*, links to its SRS requirements, and has
acceptance criteria in **Given / When / Then** form. Points are relative effort (Fibonacci).
Priorities follow MoSCoW and match the [backlog](../planning/backlog.md).

**Personas**
- **Dana, developer**: builds a web app and wants a quick automated check before a release.
- **Quinn, QA tester**: does exploratory testing and wants the boring checks automated.
- **Pat, presenter**: a classmate who demos and explains Bug Hunter in class.

---

## Epic A: Accounts and access

### US-1: Register an account
As **Dana**, I want to create an account so that my projects and results are private to me.
- **Requirements:** FR-1, NFR-8
- **Priority:** Must
- **Points:** 2

Acceptance criteria:
- **Given** I am on the register page, **when** I submit a new email and a password of ≥ 10 characters, **then** my account is created and I am logged in.
- **Given** an account with my email exists, **when** I register again, **then** I see "email already registered" and no account is created.
- **Given** I enter a 6-character password, **when** I submit, **then** I see a validation message and nothing is sent to the server.
- **Given** an account is created, **when** the database is inspected, **then** the password is stored only as an Argon2 or bcrypt hash.

### US-2: Log in and out securely
As **Dana**, I want to log in and out so that only I can use my account.
- **Requirements:** FR-2, NFR-9
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** valid credentials, **when** I log in, **then** an httpOnly, SameSite cookie is set and I am redirected to my projects.
- **Given** wrong credentials, **when** I log in, **then** I see a generic "invalid email or password" message.
- **Given** 10 failed logins within a minute, **when** I try again, **then** the request is rate-limited (HTTP 429).
- **Given** I am logged in, **when** I log out, **then** the session cookie is cleared and protected pages redirect to login.

### US-3: Keep my data isolated
As **Dana**, I want my projects to be invisible to other users so that my test results stay confidential.
- **Requirements:** FR-3
- **Priority:** Must
- **Points:** 2

Acceptance criteria:
- **Given** user B owns project 42, **when** I request `/api/projects/42` or any of its runs, bugs or reports, **then** I get HTTP 404.
- **Given** I list projects, **when** the response arrives, **then** it contains only my projects.

## Epic B: Projects

### US-4: Manage projects
As **Dana**, I want to create, edit and delete projects for my sites so that I can organise my scans.
- **Requirements:** FR-4
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** I am logged in, **when** I create a project with a name and `https://shop.example.com`, **then** it appears in my project list.
- **Given** I enter `ftp://x` or `not a url`, **when** I save, **then** I see "enter an http(s) URL".
- **Given** a project with runs, **when** I delete it and confirm, **then** the project, its runs, bugs and screenshots are removed.

### US-5: Store test credentials safely
As **Quinn**, I want to save a test login for my site so that the agent can test pages behind login.
- **Requirements:** FR-5, NFR-8
- **Priority:** Should
- **Points:** 3

Acceptance criteria:
- **Given** I save a username and password for a project, **when** the value is stored, **then** the database contains only ciphertext.
- **Given** stored credentials, **when** I view the project, **then** the password is masked and never returned in full by the API.
- **Given** the encryption key is missing, **when** the backend starts, **then** it refuses to start with a clear error.

### US-6: Confirm permission to test
As a **target site owner**, I want Bug Hunter to require testing consent so that nobody scans my site without permission.
- **Requirements:** FR-6, NFR-11
- **Priority:** Must
- **Points:** 2

Acceptance criteria:
- **Given** a project without consent, **when** I try to start a run, **then** the run is refused and I am asked to confirm permission.
- **Given** I tick "I own this site or have permission to test it", **when** I confirm, **then** my user ID and a timestamp are recorded.

## Epic C: Test runs

### US-7: Configure a run
As **Quinn**, I want to configure step and time limits, the LLM provider, detectors and a focus so that a run fits my needs.
- **Requirements:** FR-7, NFR-18, NFR-20
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** the run form, **when** I open it, **then** the defaults are 30 steps, 5 minutes, the configured provider, and all detectors enabled.
- **Given** I enter 500 steps, **when** I submit, **then** I see "max steps must be between 1 and 100".
- **Given** I choose Gemini, **when** I view the form, **then** a notice explains that free-tier providers may use submitted data and that Ollama keeps data local.

### US-8: Start a run in the background
As **Dana**, I want a run to execute in the background so that I can keep using the dashboard.
- **Requirements:** FR-8, FR-10, NFR-2
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a project with consent, **when** I click "Start run", **then** I receive a run ID within 1 s and the run is `queued`.
- **Given** a queued run, **when** the worker picks it up, **then** its state becomes `running` with a start timestamp.
- **Given** a running run, **when** I browse other pages, **then** API responses stay under 300 ms (p95).

### US-9: Cancel a run
As **Quinn**, I want to cancel a run so that I can stop a misconfigured scan.
- **Requirements:** FR-9, FR-10
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** a running run, **when** I click "Cancel", **then** the agent stops within 10 s and the state becomes `cancelled`.
- **Given** a cancelled run, **when** I open it, **then** the steps and bugs recorded before cancellation are shown.

## Epic D: AI agent

### US-10: Observe the page like a tester
As **the agent**, I want a compact description of the current page so that the LLM can choose a meaningful action.
- **Requirements:** FR-11
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a loaded page, **when** the agent observes, **then** it records a screenshot, URL, title, and every visible interactive element with a stable ID, role, label and type.
- **Given** the same page observed twice, **when** the elements are compared, **then** unchanged elements have the same IDs.
- **Given** hidden or disabled elements, **when** the agent observes, **then** they are excluded or flagged as disabled.

### US-11: Decide the next action with an LLM
As **the agent**, I want the LLM to return the next action as validated JSON so that exploration is goal-directed rather than random.
- **Requirements:** FR-12, FR-18, NFR-12
- **Priority:** Must
- **Points:** 8

Acceptance criteria:
- **Given** an observation and history, **when** the LLM answers, **then** the answer parses into exactly one action: click, type, select, navigate, back, scroll or finish.
- **Given** the provider is set to `ollama`, **when** a run starts, **then** the Ollama provider is used without changes to the agent loop.
- **Given** a new provider class registered in a test, **when** it is configured, **then** the agent uses it (pluggability).

### US-12: Recover from invalid LLM output
As **Quinn**, I want runs to survive malformed LLM answers so that one bad response does not waste a run.
- **Requirements:** FR-13, NFR-5
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** the LLM returns invalid JSON, **when** the agent validates it, **then** it re-prompts with the validation error (at most 2 retries).
- **Given** 3 consecutive invalid answers, **when** retries are exhausted, **then** the agent performs a safe fallback action and the run continues.
- **Given** an action that targets a non-existent element ID, **when** it is validated, **then** it is treated as invalid output.

### US-13: Execute and record each step
As **Dana**, I want every action recorded so that I can see exactly what the agent did.
- **Requirements:** FR-14
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a valid action, **when** it executes, **then** the step stores the action, target, input, outcome, duration and screenshot.
- **Given** a click that triggers navigation, **when** the page loads, **then** the next observation reflects the new page.
- **Given** an action that throws (for example the element is detached), **when** it fails, **then** the failure is recorded and the run continues.

### US-14: Test forms with edge-case inputs
As **Quinn**, I want the agent to try boundary and invalid inputs so that validation bugs are found automatically.
- **Requirements:** FR-15
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a numeric field, **when** the agent fills it, **then** it tries values such as -1, 0 and a very large number across the run.
- **Given** a text field, **when** the agent fills it, **then** it tries empty input, ≥ 5,000 characters, Unicode and emoji, and script- or SQL-like strings.
- **Given** a field named like "email", **when** the agent fills it, **then** it uses both valid and malformed emails.

### US-15: Keep the agent safe
As a **target site owner**, I want strict guardrails so that the agent cannot cause harm or leave my site.
- **Requirements:** FR-16, NFR-11
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a link to another domain, **when** the agent tries to follow it, **then** navigation is blocked and logged as a skipped action.
- **Given** a form containing a card-number field, **when** the agent tries to submit it, **then** the submission is blocked.
- **Given** max steps 30 or max duration 5 min, **when** either limit is reached, **then** the run stops as `completed` or `timed_out`.
- **Given** a button labelled "Delete account", **when** the deny-list matches, **then** the agent never clicks it.

### US-16: Survive LLM rate limits
As **Quinn**, I want runs to continue when the free LLM tier rate-limits us so that scans still finish.
- **Requirements:** FR-17, FR-18, NFR-5
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** Gemini returns HTTP 429, **when** the agent calls it, **then** it retries with exponential backoff and jitter (max 3 tries).
- **Given** retries are exhausted and Ollama is configured as fallback, **when** the next call happens, **then** Ollama answers and the switch is logged.
- **Given** all providers fail, **when** retries are exhausted, **then** the run ends as `failed` and its partial results are kept.

## Epic E: Bug detection

### US-17: Detect JavaScript errors
As **Dana**, I want console errors and uncaught exceptions reported so that I find front-end crashes.
- **Requirements:** FR-19
- **Priority:** Must
- **Points:** 2

Acceptance criteria:
- **Given** a page that throws `TypeError` on click, **when** the agent clicks, **then** a bug in category "console" is reported with the message and source.
- **Given** only `console.log` and `console.warn` output, **when** checks run, **then** no bug is reported.

### US-18: Detect HTTP errors and broken links
As **Dana**, I want failing requests and broken links reported so that I find server errors and dead pages.
- **Requirements:** FR-20
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** an XHR that returns 500, **when** it happens, **then** a "network" bug records the URL, method and status.
- **Given** a same-domain link that returns 404, **when** links are checked, **then** a "broken link" bug is reported with the page it was found on.
- **Given** a link to an external domain, **when** links are checked, **then** it is not requested (domain lock).

### US-19: Detect slow pages
As **Dana**, I want slow pages reported so that I can fix performance problems.
- **Requirements:** FR-21
- **Priority:** Must
- **Points:** 2

Acceptance criteria:
- **Given** a page that loads in 4 s with a 3 s threshold, **when** it loads, **then** a "performance" bug records the measured time.
- **Given** a page that never finishes loading, **when** 15 s pass, **then** a timeout bug is reported and the agent continues.

### US-20: Detect visual and layout problems
As **Quinn**, I want a vision model to flag layout problems so that I catch issues that code checks miss.
- **Requirements:** FR-22, NFR-18
- **Priority:** Should
- **Points:** 5

Acceptance criteria:
- **Given** a screenshot with overlapping elements, **when** the visual check runs, **then** a "visual" bug is reported with a description and a confidence value.
- **Given** visual checks are disabled in the run configuration, **when** the run executes, **then** no screenshots are sent for visual judgement.
- **Given** a confidence below the threshold (default 0.6), **when** a candidate is produced, **then** it is not reported.

### US-21: Detect input-validation and logic problems
As **Quinn**, I want accepted invalid inputs and input-triggered crashes reported so that I find validation gaps.
- **Requirements:** FR-23
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a form that accepts age -5 and shows a success message, **when** the agent submits it, **then** a "validation" bug is reported with the input used.
- **Given** a 5,000-character input that causes HTTP 500, **when** it is submitted, **then** a bug links the input to the crash.

### US-22: Get clear, deduplicated bug reports
As **Dana**, I want each bug to have a severity, evidence and reproduction steps, without duplicates, so that I can act on it right away.
- **Requirements:** FR-24, FR-25, FR-26
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a detected bug, **when** I open it, **then** I see the title, category, severity, URL, screenshot, evidence and numbered reproduction steps.
- **Given** the same console error on 5 steps, **when** the run ends, **then** one bug is shown with an occurrence count of 5.
- **Given** an HTTP 500 on a document request, **when** severity is assigned, **then** it is at least "high" (deterministic rule).

## Epic F: Live view, results and reports

### US-23: Watch a run live
As **Pat**, I want to watch the agent work in real time so that the demo is engaging and understandable.
- **Requirements:** FR-27, NFR-2
- **Priority:** Must
- **Points:** 8

Acceptance criteria:
- **Given** a running run, **when** I open its page, **then** I see the latest screenshot, a growing action log and a live bug counter.
- **Given** a new step completes, **when** the event is published, **then** it appears in the UI within 2 s.
- **Given** the WebSocket disconnects, **when** it reconnects, **then** the missed events are loaded and the view is consistent.

### US-24: Browse results
As **Dana**, I want bugs grouped and filterable by severity and category so that I fix the most important ones first.
- **Requirements:** FR-28
- **Priority:** Must
- **Points:** 5

Acceptance criteria:
- **Given** a finished run, **when** I open results, **then** I see counts per severity and a list sorted from critical to low.
- **Given** I filter by category "network", **when** the filter applies, **then** only network bugs are shown.

### US-25: Triage bugs
As **Quinn**, I want to mark bugs as confirmed or false positive so that results become more trustworthy.
- **Requirements:** FR-29
- **Priority:** Should
- **Points:** 2

Acceptance criteria:
- **Given** a bug, **when** I mark it as a false positive, **then** the mark is saved and the run's precision statistic updates.

### US-26: Compare runs over time
As **Dana**, I want to compare two runs so that I can see what my fixes changed.
- **Requirements:** FR-30
- **Priority:** Should
- **Points:** 5

Acceptance criteria:
- **Given** two runs of the same project, **when** I compare them, **then** bugs are labelled new, fixed or persisting.
- **Given** a project, **when** I open its history, **then** runs are listed newest first with state, duration and bug count.

### US-27: Export a report
As **Dana**, I want to export an HTML or PDF report so that I can share results with my team.
- **Requirements:** FR-31
- **Priority:** Should
- **Points:** 5

Acceptance criteria:
- **Given** a finished run, **when** I export HTML, **then** I get one self-contained file with embedded screenshots.
- **Given** a finished run, **when** I export PDF, **then** the PDF contains the summary, every bug and its reproduction steps.

## Epic G: Demo site and evaluation

### US-28: A buggy demo site
As **Pat**, I want a demo site with known bugs so that the demo is reliable and the results can be checked.
- **Requirements:** FR-32
- **Priority:** Must
- **Points:** 8

Acceptance criteria:
- **Given** the demo site, **when** I read `planted_bugs.json`, **then** it lists ≥ 15 bugs with ID, category, location, description and reproduction steps.
- **Given** the five categories, **when** I count planted bugs, **then** each category has at least 2.
- **Given** any planted bug, **when** I follow its reproduction steps by hand, **then** the bug occurs.

### US-29: Measure the agent's quality
As **the course instructor**, I want measured recall and precision so that the AI's effectiveness is evidenced, not claimed.
- **Requirements:** FR-33, NFR-1, NFR-7, NFR-19
- **Priority:** Must
- **Points:** 8

Acceptance criteria:
- **Given** the harness, **when** I run `--runs 10`, **then** it outputs recall, precision, false-positive rate, mean duration and LLM calls per run, overall and per category.
- **Given** two configurations (for example a random-click baseline vs. the AI agent), **when** both are evaluated, **then** a comparison table and charts are generated.
- **Given** the same seed and configuration, **when** the harness is re-run, **then** the procedure is reproducible from the README instructions.

## Epic H: Operation

### US-30: Start everything with one command
As **Dana**, I want to start the whole system with one command so that setup takes minutes.
- **Requirements:** FR-34, FR-35, NFR-17
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** a fresh clone with Docker installed, **when** I run `docker compose up`, **then** all services become healthy without editing any file.
- **Given** the stack is up, **when** I call `/api/health`, **then** it returns `{"status": "ok", ...}`.

## Epic I: Presentation

### US-31: Present with confidence
As **Pat**, I want a demo script, a backup video and a Q&A brief so that I can present Bug Hunter confidently without having built it.
- **Requirements:** NFR-15
- **Priority:** Must
- **Points:** 3

Acceptance criteria:
- **Given** the demo script, **when** I rehearse, **then** the live demo fits in 3 minutes, with exact clicks and talking points.
- **Given** the live demo fails (network or rate limit), **when** I switch to plan B, **then** a pre-recorded video and a local-only (Ollama) run are ready.
- **Given** the Q&A brief, **when** I am asked about architecture, AI evaluation or ethics, **then** I have short, accurate answers.

## Epic J: Stretch goals

### US-32: Scan from the command line
As **Dana**, I want a CLI so that I can scan without the dashboard.
- **Requirements:** FR-36
- **Priority:** Could
- **Points:** 3

Acceptance criteria:
- **Given** the CLI, **when** I run `bughunter scan <url> --steps 50 --report report.html`, **then** an HTML report is written and the exit code is non-zero if critical bugs were found.

### US-33: Scan on every pull request
As **Dana**, I want a GitHub Action so that each PR is scanned automatically.
- **Requirements:** FR-37
- **Priority:** Could
- **Points:** 3

Acceptance criteria:
- **Given** a PR in a repo using the action, **when** CI runs, **then** a scan summary is posted as a PR comment.

### US-34: Watch a recording of each bug
As **Quinn**, I want a short recording of the steps before each bug so that reproduction is obvious.
- **Requirements:** FR-38
- **Priority:** Could
- **Points:** 5

Acceptance criteria:
- **Given** a bug, **when** I open it, **then** a video or GIF of the preceding steps plays.
