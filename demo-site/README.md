# Pebble & Pine: the demo shop

A small online shop with **20 deliberately planted bugs**. It is the target for Bug Hunter demos
and the ground truth for measuring the agent's recall and precision (FR-32, FR-33).

Every planted bug has a switch, so the same shop can run with all bugs, with none, or with any
subset. The clean shop (`DEMO_BUGS=none`) is fully working: any bug the agent reports there is
a false positive.

## Run it

```bash
docker compose up demo-site            # http://localhost:8080, all bugs on
# or, without Docker:
pip install -e "./demo-site[dev]"
uvicorn bughunter_demo.main:app --port 8080
```

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_BUGS` | `all` | `all`, `none`, or a comma-separated list of IDs, for example `NET-2,VAL-5`. An unknown ID stops the shop from starting. |
| `DEMO_SLOW_SCALE` | `1.0` | Multiplies the planted delays (the tests use `0.2`). |
| `DEMO_USERNAME` | `shopper@example.com` | The test account's e-mail. |
| `DEMO_PASSWORD` | (unset) | The test account's password. Unset, nobody can sign in; no password is part of the code (ADR 0017). |

## Pages

Home `/`, products `/products`, product `/products/<1–6>`, deals `/deals`, search `/search?q=`,
cart `/cart`, checkout `/checkout`, orders `/account/orders`, sign-up `/signup`, sign-in
`/login`, account `/account` (signed in only; otherwise it redirects to `/login`), contact
`/contact`, about `/about`, shipping `/shipping`. Health check: `/healthz` (not linked).
Signing in has no planted bug; it is there to test logged-in runs.

## Planted bugs

The full ground truth, with reproduction steps, expected and actual behaviour and the matching
rule used by the evaluation, is in [`planted_bugs.json`](planted_bugs.json) (schema:
[`planted_bugs.schema.json`](planted_bugs.schema.json)).

| ID | Category | Title | Expected severity | Holdout |
|---|---|---|---|---|
| CON-1 | console | Home page throws a script error on load | high | no |
| CON-2 | console | 'Add to wishlist' button throws an error | high | no |
| CON-3 | console | Applying a coupon causes an unhandled promise rejection | high | no |
| CON-4 | console | Chat widget logs an error after sending a contact message | medium | yes |
| NET-1 | network | Footer link 'Shipping & returns' is broken | medium | no |
| NET-2 | network | Cast-iron skillet product page returns a server error | critical | no |
| NET-3 | network | Reviews request fails for a product without reviews | high | no |
| NET-4 | network | Newsletter sign-up calls a misspelled endpoint | low | yes |
| PERF-1 | performance | Deals page takes about 4 seconds to load | low | no |
| PERF-2 | performance | Order history takes about 7 seconds to load | medium | no |
| PERF-3 | performance | About page is held up by a slow store-map script | low | yes |
| VIS-1 | visual | Home page heading overlaps the subtitle | medium | no |
| VIS-2 | visual | Walnut cutting board photo is broken | medium | no |
| VIS-3 | visual | 'Place order' button text is invisible | high | no |
| VIS-4 | visual | Long product name is cut off on the products page | medium | yes |
| VAL-1 | validation | Sign-up accepts an invalid email address | medium | no |
| VAL-2 | validation | Cart accepts a negative quantity | high | no |
| VAL-3 | validation | Long contact message crashes the server | high | no |
| VAL-4 | validation | Sign-up accepts passwords that do not match | medium | yes |
| VAL-5 | validation | Search crashes on an apostrophe | high | no |

**Holdout** bugs (one per category) are not used when tuning the agent's prompts and detectors,
and are reported separately in the evaluation (risk R-13). Expected severities follow the
detector rules in [agent-design.md §9](../docs/architecture/agent-design.md#9-detection-severity-and-deduplication).

**Matching rule** (used by the Phase 8 evaluation): a bug reported by the agent matches a planted
bug when its category is in `match.categories`, its page path matches `match.path_regex` and, if
`match.keywords` is given, its title or description contains one of the keywords. Server errors
caused by bad input (VAL-3, VAL-5) may be reported as validation or network bugs.

**Freezing:** the list was frozen on 2026-12-05, before any agent tuning. Changing it needs a new
`version` and a note in the evaluation report.

**Changes**

- **1.1.0** (2026-12-05): stricter keywords for VIS-1, VIS-3 and VIS-4. The generic words
  `text`, `title`, `button` and `name` let any visual report on the right page count, including
  a hallucinated "'Beeswax candle trio' overlaps the product image" credited as VIS-4 in an
  early run. The keywords now name the actual defect. Bugs and paths are unchanged; the
  change can only lower measured recall.

## How the bugs are tested

`pytest` in this folder starts the shop on real ports and drives it with Chromium:

- **One reproduction test per bug** follows the steps in `planted_bugs.json`. It runs on four
  shops: all bugs, no bugs, and two half-buggy shops (odd and even IDs). The bug must appear
  exactly when its own switch is on, which also proves that the bugs do not depend on each other.
- **The clean shop is really clean:** a crawler visits every linked page and checks there are no
  console errors, no failed requests and no slow pages.
- **No hints:** the HTML, scripts and styles the agent can see never mention bugs or their IDs.
- **The ground truth is consistent:** `planted_bugs.json` matches its schema, the IDs in the code,
  the tests and the table above; every category has at least two bugs.
