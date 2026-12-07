# Demo script (3 minutes)

For the presenters. Rehearse it twice with the stack running; every click and every sentence
is here. A live run takes 3–4 minutes, longer than the demo, so you **start a run live** and
**show the results of a run finished beforehand**.

## The day before (15 minutes)

1. `docker compose up -d` in the project folder; open http://localhost:3000 and sign in.
2. Make sure a project **"Demo shop"** exists with Site URL `http://demo-site:8080` and its
   testing permission confirmed.
3. Have **two finished runs** of it (for the comparison): if needed, start two runs with
   *Gemini*, 30 steps, and wait for both to finish. Review two or three of their bugs
   (*Confirmed*), so the precision shows.
4. Check plan B: Ollama is running (`ollama list` shows `gemma3:4b`), and the backup video
   plays on the presenting laptop.
5. Do not run other Gemini jobs that day or the morning of the talk: the free tier allows a
   limited number of requests per day.

## On stage

Before you start: the browser shows the **Demo shop** project page, zoom at 125%, other tabs
closed, notifications off.

| Time | Do | Say |
|---|---|---|
| 0:00 | (Project page on screen) | "Testing a website by hand is slow, and automated tests only check what someone wrote down. Bug Hunter is an AI that explores a site like a human tester and reports what breaks." |
| 0:15 | Click **New run**. Point at **Max steps 30**, **Time limit 5**, **AI model: Gemini (Google, online)**, **Look for** (all ticked). Click **Start run**. | "We give it a site, a step limit and a time limit. It never leaves the site, never pays, and never sees saved passwords." |
| 0:35 | Run page: wait for **Running** and the first screenshot (10–20 s). Point at the **Actions** list. | "Each step it looks at the page, decides what to try, and says why: here it opens the sign-up form to try an invalid e-mail." (Read the reason of the newest step.) |
| 1:05 | Click the back link to the project, open the **finished run** at the top of the history. | "A run takes about three and a half minutes, so here is one from before." |
| 1:15 | **Results**: point at the severity counts; open the first **High** bug. | "Every bug has a severity, steps to reproduce it, and a screenshot. A developer can follow these steps and see the bug." Scroll through the steps and the screenshot. |
| 1:45 | Under **Review of this bug** choose **Confirmed**. Go back. | "The AI can be wrong, so you review its reports. That gives the run's precision: how many reports were real." |
| 2:05 | **Compare with an earlier run**: choose the other finished run. | "After a fix, compare two runs: new bugs, fixed bugs, and bugs still there." |
| 2:20 | **Download PDF** (or open the evaluation slide) | "And here is how well it works." |
| 2:30 | Evaluation slide | "On our demo shop with 20 planted bugs, it found 63% per run against 40% for random clicking, and every bug it reported was real. Five bugs were hidden from us while building it; it found 56% of those." |
| 2:50 | — | "It runs on a laptop, keeps data local with Ollama, and has more than 1,700 automated tests. Thank you." |

## Plan B

| What fails | What you do | Say |
|---|---|---|
| The run fails with "rate limited" or "high demand" (Google's free tier) | Click **New run** again, choose **Ollama (on this computer)**, **Start run**. Show it running for 10 s, then continue at 1:05. | "The free online AI is busy; it also runs privately on this laptop, just slower." |
| The page does not load, or the laptop misbehaves | Play the backup video from 0:15 and talk over it with the same lines. | "Here is a recording of the same demo." |
| A question you cannot answer | "Good question; the developer can answer that in detail afterwards." | — |

## Recording the backup video (10 minutes, once)

1. Prepare as for the talk (the day-before list).
2. On macOS: QuickTime Player → File → New Screen Recording → record the browser window only.
3. Do the clicks of 0:15 to 2:30 calmly, without talking (the presenter talks over it).
   Wait on the run page until two or three steps have appeared.
4. Save it as `bug-hunter-demo.mov` on the presenting laptop **and** on a USB stick.
