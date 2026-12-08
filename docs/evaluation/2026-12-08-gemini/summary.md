# Bug Hunter evaluation

- **Target:** http://127.0.0.1:8080 (20 planted bugs, ground truth 1.1.0, holdout: CON-4, NET-4, PERF-3, VIS-4, VAL-4)
- **Runs:** 10 per configuration on the buggy shop, 2 on the clean shop
- **Limits:** 30 steps, 5 min per run; seed 1
- **Started:** 2026-12-08T08:56:55+00:00; LLM gemini:gemini-3.5-flash-lite
- **ai:** LLM chooses actions; detectors and the logic judge
- **random:** random clicks and edge-case values; deterministic detectors only

## Results

| Configuration | Recall | Recall SD | Seen | Holdout | Precision | FP/run | False alarms/clean run | Mean time | ≤ 5 min | LLM calls | Failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ai | 66% | 9 pp | 63% | 76% | 100% | 0.0 | 0.0 | 174 s | 100% | 31.0 | 1 |
| random | 40% | 6 pp | 40% | 38% | 100% | 0.0 | 0.0 | 44 s | 100% | 0.0 | 0 |

Recall: share of planted bugs found per run (mean). Recall SD: standard deviation across runs (NFR-7 target ≤ 15 pp). Seen / Holdout: recall on bugs known while tuning / held out (risk R-13). Precision: reports that match a planted bug. FP/run: reports that match none. False alarms on the clean shop are all false positives. Failed: runs that failed (no LLM or browser); a run that failed before its first step is left out of every other column, one that failed part-way is scored on what it found.

## Recall per category

| Configuration | console | network | performance | visual | validation |
| --- | ---: | ---: | ---: | ---: | ---: |
| ai | 50% | 78% | 97% | 85% | 38% |
| random | 32% | 52% | 73% | 57% | 0% |

## How often each planted bug was found

| Bug | Title | ai | random |
| --- | --- | ---: | ---: |
| CON-1 | Home page throws a script error on load | 100% | 100% |
| CON-2 | 'Add to wishlist' button throws an error | 0% | 30% |
| CON-3 | Applying a coupon causes an unhandled promise rejection | 20% | 0% |
| CON-4 | Chat widget logs an error after sending a contact message (holdout) | 80% | 0% |
| NET-1 | Footer link 'Shipping & returns' is broken | 100% | 100% |
| NET-2 | Cast-iron skillet product page returns a server error | 100% | 90% |
| NET-3 | Reviews request fails for a product without reviews | 20% | 20% |
| NET-4 | Newsletter sign-up calls a misspelled endpoint (holdout) | 90% | 0% |
| PERF-1 | Deals page takes about 4 seconds to load | 100% | 70% |
| PERF-2 | Order history takes about 7 seconds to load | 100% | 50% |
| PERF-3 | About page is held up by a slow store-map script (holdout) | 90% | 100% |
| VIS-1 | Home page heading overlaps the subtitle | 100% | 100% |
| VIS-2 | Walnut cutting board photo is broken | 70% | 40% |
| VIS-3 | 'Place order' button text is invisible | 70% | 0% |
| VIS-4 | Long product name is cut off on the products page (holdout) | 100% | 90% |
| VAL-1 | Sign-up accepts an invalid email address | 0% | 0% |
| VAL-2 | Cart accepts a negative quantity | 90% | 0% |
| VAL-3 | Long contact message crashes the server | 10% | 0% |
| VAL-4 | Sign-up accepts passwords that do not match (holdout) | 20% | 0% |
| VAL-5 | Search crashes on an apostrophe | 70% | 0% |

## Runs

| Configuration | Shop | Run | Status | Found | FP | Time | Report |
| --- | --- | ---: | --- | --- | ---: | ---: | --- |
| ai | buggy | 1 | completed | CON-1, VAL-5, VAL-4, VIS-3, NET-3, VIS-1, VIS-4, PERF-2, CON-4, NET-1, VAL-2, VIS-2, NET-2, NET-4, PERF-1, PERF-3 | 0 | 167 s | ai/buggy-01 |
| ai | buggy | 2 | completed | CON-1, VAL-5, VIS-3, VIS-1, VIS-4, PERF-2, CON-4, NET-1, VAL-2, VIS-2, NET-2, NET-4, PERF-1, PERF-3 | 0 | 148 s | ai/buggy-02 |
| ai | buggy | 3 | completed | CON-1, VAL-2, CON-3, VIS-3, VIS-1, VIS-4, CON-4, NET-1, PERF-2, VIS-2, NET-2, NET-4, PERF-1, PERF-3 | 0 | 192 s | ai/buggy-03 |
| ai | buggy | 4 | completed | CON-1, VAL-5, VAL-2, VIS-3, VIS-1, VIS-4, PERF-2, CON-4, NET-1, VIS-2, NET-2, NET-4, PERF-1, PERF-3 | 0 | 170 s | ai/buggy-04 |
| ai | buggy | 5 | completed | CON-1, VAL-5, VIS-3, VIS-1, VIS-4, PERF-2, CON-4, NET-1, NET-2, PERF-1, PERF-3 | 0 | 227 s | ai/buggy-05 |
| ai | buggy | 6 | completed | CON-1, VAL-2, VAL-4, VIS-1, VIS-4, PERF-2, CON-4, NET-1, NET-2, NET-4, PERF-1, PERF-3 | 0 | 178 s | ai/buggy-06 |
| ai | buggy | 7 | failed | CON-1, VAL-5, PERF-2, VIS-1, VIS-4, VAL-2, NET-1, NET-2, NET-4, PERF-1 | 0 | 120 s | ai/buggy-07 |
| ai | buggy | 8 | completed | CON-1, VAL-5, VAL-2, VIS-3, VIS-1, VIS-4, PERF-2, CON-4, NET-1, VIS-2, NET-2, PERF-1, PERF-3, NET-4 | 0 | 139 s | ai/buggy-08 |
| ai | buggy | 9 | completed | NET-2, CON-1, VAL-5, VAL-2, VAL-3, NET-3, VIS-1, VIS-4, PERF-2, NET-1, VIS-2, NET-4, PERF-1, PERF-3 | 0 | 214 s | ai/buggy-09 |
| ai | buggy | 10 | completed | CON-1, VAL-2, CON-3, VIS-3, VIS-1, VIS-4, PERF-2, CON-4, NET-1, VIS-2, NET-2, NET-4, PERF-1, PERF-3 | 0 | 188 s | ai/buggy-10 |
| ai | clean | 1 | completed | - | 0 | 171 s | ai/clean-01 |
| ai | clean | 2 | completed | - | 0 | 227 s | ai/clean-02 |
| random | buggy | 1 | completed | CON-1, NET-3, CON-2, VIS-1, VIS-4, NET-1, PERF-2, NET-2, PERF-1, PERF-3 | 0 | 49 s | random/buggy-01 |
| random | buggy | 2 | completed | NET-2, CON-1, VIS-1, NET-1, VIS-4, PERF-3, PERF-1 | 0 | 42 s | random/buggy-02 |
| random | buggy | 3 | completed | CON-1, VIS-1, VIS-4, NET-1, NET-2, PERF-3 | 0 | 34 s | random/buggy-03 |
| random | buggy | 4 | completed | CON-1, VIS-1, VIS-2, NET-1, PERF-2, PERF-3, PERF-1 | 0 | 66 s | random/buggy-04 |
| random | buggy | 5 | completed | CON-1, NET-3, VIS-1, VIS-2, NET-1, PERF-2, VIS-4, NET-2, PERF-3 | 0 | 29 s | random/buggy-05 |
| random | buggy | 6 | completed | CON-1, VIS-1, VIS-4, NET-1, NET-2, PERF-1, PERF-3 | 0 | 43 s | random/buggy-06 |
| random | buggy | 7 | completed | NET-2, CON-1, CON-2, VIS-1, VIS-4, NET-1, VIS-2, PERF-3, PERF-1 | 0 | 38 s | random/buggy-07 |
| random | buggy | 8 | completed | CON-1, VIS-1, NET-1, VIS-4, PERF-2, NET-2, PERF-3, PERF-1 | 0 | 40 s | random/buggy-08 |
| random | buggy | 9 | completed | CON-1, VIS-1, NET-1, VIS-4, VIS-2, NET-2, PERF-1, PERF-3 | 0 | 45 s | random/buggy-09 |
| random | buggy | 10 | completed | NET-2, CON-1, CON-2, VIS-1, VIS-4, PERF-2, NET-1, PERF-3 | 0 | 48 s | random/buggy-10 |
| random | clean | 1 | completed | - | 0 | 14 s | random/clean-01 |
| random | clean | 2 | completed | - | 0 | 13 s | random/clean-02 |
