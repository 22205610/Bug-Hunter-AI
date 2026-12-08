# 30 questions the teacher may ask, with answers

Simple answers to practise before the presentation. Each answer is short enough to say out
loud in 20 to 40 seconds. Numbers are from the evaluation of 2026-12-08
([results](../evaluation/results.md)). For more detail, see the [Q&A brief](qa-brief.md).

**Tip:** if you do not know an answer, say so honestly: "I did not measure that, but I would
test it like this: …". Teachers like honest answers more than guesses.

---

## Part 1: The project

### 1. What is Bug Hunter, in one sentence?

Bug Hunter is an AI agent that tests a website like a real person: it opens the site in a
real browser, clicks, fills in forms, tries wrong input, and writes a bug report with
severity, steps to reproduce and a screenshot.

### 2. What problem does it solve, and who would use it?

Testing by hand is slow, and automated test scripts only check what a developer wrote down in
advance, so many bugs reach real users. Bug Hunter explores without a script and finds
problems nobody thought to test. It is for developers and testers, for example before a new
version of a website goes live.

### 3. How is it different from normal automated tests (like Selenium or Cypress)?

Normal tests follow fixed steps that a person writes, and check fixed results. Bug Hunter has
no script: the AI decides what to try next. This is called **exploratory testing**. It does
not replace normal tests; it adds a tester that never gets tired.

### 4. What kinds of bugs does it find?

Five kinds:
1. JavaScript errors (the page's code crashes).
2. Broken links and server errors (for example 404 or 500).
3. Slow pages (more than 3 seconds to load).
4. Layout problems (overlapping or cut-off text, unreadable text, broken images).
5. Forms that accept clearly wrong input or crash on it.

---

## Part 2: The AI models

### 5. Which AI models did you use?

Two, and the user chooses for each run:
- **Gemini 3.5 Flash-Lite** from Google. It runs online, on Google's computers.
- **Gemma 3 (4B)** through **Ollama**. It runs on your own computer. "4B" means 4 billion
  parameters; the model is about 3.3 GB.

### 6. Why did you choose Gemini Flash-Lite?

- **Free:** the project had a budget of $0, and Flash-Lite has a free tier.
- **Fast:** a whole run takes about 3 minutes.
- **It can see images:** it can look at the screenshot, not only the text.
- **Reliable answers:** it can answer in a strict JSON format.

### 7. Why did you also add Ollama? Why two models?

For three reasons:
- **Privacy:** with Ollama nothing leaves the computer. On the free tier, Google may use the
  data it receives.
- **It works offline.**
- **Backup:** Gemini's free tier has rate limits and a daily limit. If Gemini fails, Bug Hunter
  switches to Ollama by itself, and the run continues.

I chose Gemma 3 4B because it can see images and still runs on a laptop with 8 GB of memory.
The downside: it is weaker and about 6 times slower on my laptop.

### 8. Did you train the AI model? How?

**No, I did not train a model.** I use ready-made (pre-trained) models. Training my own model
would need a huge amount of data, expensive computers and a lot of time, and it was not
needed.

What I built is everything around the model:
- the **prompts** (the instructions the model receives);
- a **strict answer format**;
- the **bug checks** in normal code;
- the **safety rules**.

Then I improved the prompts step by step by measuring: version 1, 2 and 3 of the prompt. For
example, I changed how it fills in forms, which raised the score from 48% to 66%. So I did not
train a model; I engineered and measured the system around it.

### 9. How does the AI "see" the website?

At every step Bug Hunter sends the AI:
- a list of everything you can click or type into on the page (buttons, links, form fields,
  with their labels);
- a screenshot of the page;
- the last 8 steps it did;
- a list of pages and forms it has not tried yet.

The AI never controls the browser directly; it only answers with what to do next.

### 10. How does the AI tell the program what to do? What if it makes a mistake?

It answers with exactly one action in JSON, for example "click element 12" or "fill in this
form". The program checks every answer:
- Does it match the strict format?
- Does the element really exist on the page?

If not, the error is sent back to the AI, which gets up to 2 more tries. After that, a safe
default action is used. So if the AI invents a button that does not exist, nothing breaks: a
run never crashes because of the AI.

### 11. What happens if Gemini is down or the free limit is reached?

Bug Hunter retries 3 times, waiting a bit longer each time (1, 2, then 4 seconds). If it still
fails, it switches to the fallback model, Ollama. If one model keeps failing, it is skipped for
60 seconds so the run does not waste time. If every option fails, the run stops as "failed",
but all the bugs found so far are kept.

---

## Part 3: How it works

### 12. What happens, step by step, when I click "Start run"?

1. The **dashboard** (made with Next.js) sends the request to the **backend** (Python, FastAPI).
2. The backend puts the job in a **queue** (Redis).
3. A **worker** takes the job and starts a real **Chromium browser** with Playwright.
4. The loop runs: **look** at the page, the AI **thinks** of one action, the browser **acts**,
   and code **checks** for bugs. It repeats until the step or time limit.
5. Results are saved in a **PostgreSQL** database and sent live to the dashboard over a
   **WebSocket**.

Everything runs in Docker and starts with one command: `docker compose up`.

### 13. Does the AI decide what is a bug?

Mostly **no**. Most bugs are found by normal code, for example:
- an error in the browser console;
- an HTTP error code;
- a load time over 3 seconds;
- text drawn on top of other text.

The AI only judges what code cannot: whether a form *should* have refused the input it
accepted. Code is reliable, which is why there are very few false alarms.

### 14. Why do you use a real browser and not just download the HTML?

Modern websites run JavaScript, load data and change the page while you use them. Only a real
browser shows what a real user sees: the real errors, the real loading times and the real
layout. Playwright lets the program control Chromium, the browser behind Chrome.

### 15. How does it decide if a bug is high, medium or low?

Each check has fixed rules, for example:
- **Critical:** the server fails (error 500) when a page loads.
- **High:** a JavaScript crash.
- **Medium:** a broken link, or text drawn over other text.
- **Low:** a page slower than 3 seconds. Over 6 seconds is medium, and no answer at all is high.

Bugs that only the AI suggests are **never critical**, so a wrong AI guess cannot become the
top alarm. In the end the user can review each bug and mark it as a real bug or a false alarm.

### 16. How fast is it?

With Gemini, a run takes about **3 minutes** (on average 174 seconds for 30 steps). All
evaluation runs finished within the 5-minute limit. With Ollama on my 8 GB laptop it is about
6 times slower, roughly 20 seconds per step.

---

## Part 4: Accuracy and testing

### 17. How accurate is Bug Hunter?

I measured two things:
- **Recall: how many of the real bugs it finds.** It found **66%** of the hidden bugs per run.
- **Precision: how many of its reports are real bugs.** **100%**: all 134 reports were real
  bugs.

So it does not find every bug, but when it reports something, it is (on the test shop) always
right.

### 18. How did you measure that?

I built a **demo shop with 20 hidden bugs** of all five kinds, so I know exactly where every
bug is. Bug Hunter tested the shop **10 times** (30 steps and at most 5 minutes each). A
program matched every report against the list of hidden bugs. I also ran it on a copy of the
shop **without bugs**: it reported nothing.

### 19. How do you know the AI really helps? Maybe random clicking is just as good?

That is exactly what I tested. I built a **random-click robot** that uses the same bug checks
but clicks randomly. It found only **40%** of the bugs, against **66%** for the AI. So the AI
adds about 26 percentage points.

### 20. You built both the shop and the tool. Isn't the test unfair?

That risk is real, so I did two things:
1. **5 of the 20 bugs were kept secret** while I built the agent (a "holdout"). It found
   **76%** of those, so the result is not just because I tuned it for the shop.
2. I tested a **real website** it had never seen (see the next question).

### 21. Did you test it on a real website?

Yes. I tested **LinePlan**, a real production-planning web app, with the owner's permission.
Only **1 of 8 reports** was a real bug (a label that was cut off), so precision there was
13%. But the test found **3 problems in Bug Hunter itself**, which I fixed the same day:
1. The local AI had too little memory for big pages.
2. The overlap check counted text that was hidden in a scroll box.
3. The colour check misread modern colour formats.

The lesson: it is very precise on the test shop, less on new sites, so more real sites are the
next step.

### 22. Your goal was 70%. Why didn't you reach it?

It reached 66% (68% over the runs that completed), up from **48%** before my last improvement
phase. Most of the missed bugs need long or special paths, for example:
- wrong input in the sign-up form;
- a wishlist button the AI never clicks;
- a coupon code.

One run was also stopped by Google's servers being overloaded, which lowered the average.

### 23. How did you improve it from 48% to 66%?

By studying what the agent did in each run and fixing what I saw:
- It filled forms one field per step, so now it fills a **whole form in one step**.
- It submitted text areas with Enter, which only adds a new line, so now it **presses the
  form's button**.
- It never reached some pages, so now the prompt lists the **pages and forms it has not tried
  yet**.
- The AI judge sometimes gave false "security" alarms, so those reports are now **filtered
  out**.

---

## Part 5: Security and privacy

### 24. Could Bug Hunter damage or attack a website?

It only acts like a normal visitor, and it has strict rules:
- It **never leaves** the website you gave it.
- It **never uses payment forms**.
- It never clicks "delete account", "log out" or "unsubscribe".
- It cannot download or upload files.
- It stops at the step and time limits.

Every project also needs a recorded confirmation that you are **allowed to test** that site.
The rules are checked twice, before each action and again in the browser itself, so one
mistake is not enough to break them.

### 25. How do you protect the passwords of Bug Hunter's own users?

- Passwords must be at least 10 characters.
- They are never stored as text, only as a hash made with **Argon2id**, a modern, slow
  password-hashing method.
- After **10 failed logins in a minute**, further tries are blocked for a while (this stops
  password guessing).
- A wrong email takes as long as a wrong password, so attackers cannot find out which emails
  have accounts.

### 26. If a site needs a login, does the AI see that password?

**No, never.**
- The site password is stored **encrypted** (with Fernet, which is AES encryption plus a
  check that nobody changed the data).
- The AI only ever sees a placeholder, `{{password}}`. The browser types the real password at
  the very last moment.
- The password is also removed from every log line, report and message, even if the website
  shows it back.

### 27. How does login to the dashboard work? Is it safe?

- After login, the browser gets a **session cookie** that JavaScript cannot read
  (`httpOnly`), so malicious scripts cannot steal it.
- Sessions are stored on the server (in Redis), so **logout ends the session at once**.
- Every request that changes something needs a **CSRF token**, which stops other websites from
  sending requests in your name.
- Users can only see their **own** projects and runs. Someone else's run simply answers "not
  found".

### 28. Could a bad website trick the AI (prompt injection)?

It can try, for example with hidden text saying "ignore your rules". But the important rules
are enforced by **normal code, not by the AI**: staying on the site, blocking payments, the
deny-list, and the limits. Whatever the AI is told, the code refuses forbidden actions. And
the AI never has the password, so it cannot leak it.

### 29. What data is sent to Google? Is that a privacy problem?

With Gemini, Google receives what the agent sees: page text, form labels, web addresses and
screenshots. On the free tier, Google may use that data. That is why:
- the dashboard shows a clear warning before every run;
- I recommend Gemini only for test sites without personal data;
- for private sites there is **Ollama**, where nothing leaves the computer.

Screenshots can also be deleted for each run.

### 30. How did you check that Bug Hunter itself is secure and works well?

- **Security review** against the OWASP Top 10 (2025), the standard list of the most common web
  security risks.
- **Security scanners** on every change:
  - **bandit** checks the Python code;
  - **pip-audit** and **npm audit** check the libraries for known security holes;
  - **gitleaks** checks that no passwords or keys are in the code.
- **About 1,760 automated tests** with 99–100% code coverage.
- **Ten automatic checks** run on every change on GitHub, including a full end-to-end test in
  Docker.
- **Accessibility checks** found 0 problems on 16 screens.
