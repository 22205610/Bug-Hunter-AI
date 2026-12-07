# User guide

Bug Hunter tests a website for you. An AI agent opens the site in a browser, clicks, fills in
forms and tries unusual input, the way a tester exploring the site would. It reports what goes
wrong: JavaScript errors, broken links and server errors, slow pages, layout problems and
forms that accept input they should refuse. Each bug comes with steps to reproduce it and a
screenshot.

This guide follows the dashboard from your first visit to a finished report. To install Bug
Hunter, see the [README](../../README.md#quick-start); then open http://localhost:3000.

> **Only test sites you own or may test.** The agent really clicks buttons and sends forms.
> On a live site that can create accounts, send e-mails or store test data. Prefer a test or
> preview copy of your site when you have one.

## 1. Create an account

Choose **Create account**, enter your e-mail address and a password of at least 10
characters. The account lives only in your own Bug Hunter; nothing is sent anywhere. Next
time, use **Sign in**.

## 2. Create a project

A project is one website you test, with its runs and bugs.

1. On **Projects**, choose **New project**.
2. Give it a **Name** and the **Site URL**, the address the agent starts from (for example
   `https://my-site.example`). The agent never leaves that site: links to other sites are
   not followed. For the included demo shop, use `http://demo-site:8080`.
3. Choose **Create project**.

### Testing permission

Before the first run, confirm under **Testing permission**: tick **"I own this site or have
permission to test it"** and choose **Confirm permission**. Your confirmation is recorded.
Runs are refused until it is given.

### Site login (optional)

If parts of your site are only visible after signing in, save a test account under
**Site login**: the **Username or email on the site** and the **Password on the site**. The
agent then signs in during the run.

- The password is stored encrypted and is **never shown again and never sent to the AI**:
  the AI types a placeholder, and the browser fills in the real password at the last moment.
- Use a test account, not your own: the agent explores everything it can reach.
- **Replace login** or **Remove login** changes or deletes it.

## 3. Start a run

On the project page choose **New run**. The settings:

| Setting | Meaning | Default |
|---|---|---|
| **Max steps** | How many actions (click, type, open a page…) the agent may take, 1–100 | 30 |
| **Time limit (minutes)** | The run stops after this time even if steps are left | 5 |
| **AI model** | Which AI decides what to do (see below) | Gemini |
| **Look for** | Which kinds of bugs to report | all five |
| **Focus (optional)** | A hint such as "the checkout" or "the sign-up form" | — |

**Which AI model?**

| | Gemini (Google, online) | Ollama (on this computer) |
|---|---|---|
| Where it runs | On Google's computers, over the internet | On your own computer |
| Speed | A 30-step run takes about 3–4 minutes | Much slower (on 8 GB of RAM, 10 minutes or more) |
| Privacy | The page text, form labels, addresses and screenshots are sent to Google, and the free tier may use them | Nothing leaves your computer |
| Needs | A Gemini key in `.env` (free) | Ollama installed ([README](../../README.md#optional-local-llm-with-ollama)) |

Use Ollama for sites with personal or confidential data. Your saved site password is never
sent to either.

Choose **Start run**.

## 4. Watch it work

The run page updates by itself; you do not need to reload it.

- **Status:** *Queued* (waiting for the worker), then *Running*, then *Completed*,
  *Failed*, *Cancelled* or *Timed out*.
- **Live view:** the latest screenshot and the list of actions, newest first, each with the
  agent's reason, for example *Clicked "Sign in": test the login functionality*. A step
  marked *Failed* (the element could not be used) or *Blocked by a guardrail* (the agent
  wanted to leave the site, use a payment form or click "Log out") does not stop the run.
- **Bugs found** appear as soon as they are found.
- **Cancel run** stops it after the current step. Everything found so far is kept.

## 5. Read the results

When the run has ended, **Results** lists its bugs.

- **Severity:** *Critical*, *High*, *Medium* or *Low*: how much it would hurt a user.
- **Type:** *JavaScript* (an error in the page's code), *HTTP* (a broken link or a server
  error), *Speed* (a page that took more than 3 seconds), *Layout* (overlapping, cut-off or
  unreadable text, broken images) or *Validation* (a form that accepts clearly wrong input or
  crashes on it).
- Filter by severity, type and review with the check boxes; **Clear filters** shows all.

Open a bug to see its description, **steps to reproduce** (numbered, from the start page),
the screenshot and the technical evidence (for example the failing address and its status
code).

### Review each bug

The agent can be wrong. Under **Review of this bug**, mark it **Confirmed** (a real bug) or
**False positive** (not a bug). The run's **precision**, the share of reviewed reports that
were real, is shown with the results, so you can see how far to trust a run.

## 6. Reports, comparisons and clean-up

- **Report:** **Download HTML** (one file, screenshots included) or **Download PDF**, to send
  to a developer or attach to a ticket.
- **Compare with an earlier run:** pick an earlier finished run of the same project. Bugs
  are shown as *New*, *Fixed* (gone since then) or *Still there*, which is how to check a
  fix.
- **Screenshots** can show what was on your site. **Delete screenshots…** removes them for a
  run; its bugs and steps are kept.
- On the project page, **Details** changes the name, address or description
  (**Save changes**), and **Delete project…** removes the project with all its runs, bugs and
  screenshots.

## Good to know

- **Results vary between runs.** The AI does not take the same path twice. Two or three runs
  find more than one.
- **What it does not do:** it does not test for security holes (it is not a security
  scanner), it does not pay, and it does not judge whether your design looks good.
- **"Rate limited" or "high demand" failures** come from Google's free Gemini tier, which
  allows a limited number of requests per day. Wait until the next day, or use Ollama.
- **From the command line:** `bughunter scan <url>` runs the same agent without the
  dashboard and writes HTML, Markdown and JSON reports
  ([README](../../README.md#scan-from-the-command-line)).
