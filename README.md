# OPT Timeline Simulator

MKTG 4604 Value Generation Project · Fall 2026

Shows international students what happens to their work authorization under
different job decisions, side by side, with warnings when a decision would
break a rule.

## Why this exists

Take Arjun, our main demo case. He filed his OPT in November and has a job
offer starting January 12. Three obvious options:

- **Wait for normal processing.** USCIS completes 80% of these within 6
  months, pointing to May 10 — 118 days after his job starts. Offer lost.
- **Pay $1780 for premium processing.** The 30-business-day guarantee ends
  January 14, two days too late. He pays and still loses the offer.
- **Ask for a later start date** (free, and what everyone would advise).
  Moving to May 10 creates 125 unemployment days against a 90-day limit.
  Status lost.

The path that works is premium processing plus a two-day delay: $1780 and 9
unemployment days. No student works that out alone, and no existing tool
shows it.

## Run it

    pip install streamlit pandas
    streamlit run app.py --browser.gatherUsageStats false --server.address localhost

Then open http://localhost:8501

Both flags stop Streamlit itself from contacting the internet. The app
then makes exactly two read-only public queries, for the live rule check:
the eCFR (latest amendment date of 8 CFR 214.2) and the Federal Register
(newest five DHS documents mentioning "optional practical training"). The
queries are fixed text and send nothing a student enters. They time out
after 5 seconds; if they fail, the app shows the last saved check and
everything else works offline.

## Live rule check

The box at the top compares those two queries with the date in
`rules.json` → `_last_reviewed`, which a person sets after verifying the
rules (it covers only the entries marked `VERIFIED`; the box shows how
many, e.g. "8 of 29 rules").

- **Green:** nothing published after that date.
- **Amber:** a final rule, or an eCFR amendment of 8 CFR 214.2, is dated
  after it. 214.2 covers every visa category, so an amendment may not
  touch F-1 rules; the box says so.
- **Proposed rules** never turn it amber; they get a line, "N proposed
  rules published since D, not yet in force".
- **Not verified:** while `_last_reviewed` is not a date, the box says the
  comparison can't be made and lists what was published.

Live data never changes a calculation; it only raises a flag. The last
successful result is saved to `live_check_cache.json` (not committed).

## Enter your own situation

At the top of the page, choose **My own situation** instead of a demo
student. The first question is whether the student is on an F-1 visa; the
tool covers F-1 OPT only, so anyone else is pointed to an immigration
advisor and the form stops. The form asks only what applies: someone who hasn't filed never
sees card dates, and only someone choosing between offers sees offer rows.
Nothing entered is saved or sent anywhere.

- **Not filed yet?** The page shows whether the filing window is open, how
  many days are left, and compares filing now with filing on the last
  allowed day: the approval estimate each one leads to, and whether it
  lands before a job start.
- **Not sure** whether your degree is STEM-designated, or whether an
  employer uses E-Verify? The page runs both answers and shows what
  changes, such as 36 months of authorized work time against 12.
- **Which comparisons appear** depends on application and employment
  status (the table in `custom_profile.py`). Any that can't be worked out
  from what you entered are listed under "Not shown, and why", with the
  missing information named.

`custom_profile.py` builds the profile and `test_custom_profile.py` checks
it. The engine and comparator are the same ones the demo students use.

## How it's built

| File | What it does |
|---|---|
| `rules.json` | Every OPT rule, fee and deadline, each with a source URL and verification status. **No rule is hard-coded in the code.** Change a number here and the app's answers change. |
| `processing_times.json` | USCIS processing time, entered by hand. Their API blocks automated requests, so we chose verified manual entry over scraping. |
| `profiles.json` | Three demo students, each exercising a different use case |
| `custom_profile.py` | Turns a student's own answers into a profile, picks the scenarios that fit, and shows what each "not sure" answer changes |
| `engine.py` | Where a student stands today: dates, unemployment days, eligibility, risks |
| `comparator.py` | What happens under each scenario, with timelines and itemized costs |
| `live_check.py` | The live rule check: two fixed, read-only government queries, the cache file, and the green/amber decision. Nothing else reads it |
| `timeline_bar.py` | Draws each scenario's short timeline bar (today, job start, approval, and the stretch that overshoots), all on one scale per student |
| `action_plan.py` | The answer card at the top of the results: which options keep the student within the rules, numbered steps with dates and fees, and why the others don't. Computes nothing new |
| `app.py` | The Streamlit interface. Section 2 opens with the answer card; section 3, "Compare all options" (collapsed), is a matrix: options as columns, and only the figures that differ as rows |
| `.streamlit/config.toml` | The page theme: colors, with status colors kept for meaning only, and fonts (system fonts only, nothing downloaded) |
| `test_engine.py`, `test_comparator.py`, `test_custom_profile.py`, `test_timeline_bar.py`, `test_live_check.py`, `test_action_plan.py` | Run these to check the logic without the UI. `test_live_check.py` uses saved API responses in `test_data/live/`, plus one live check that is skipped when offline |
| `README_DATA.md` | How to look up and update the processing time |

With **Show sources and verification** on, every source carries a tag:
**Rule** for anything read from `rules.json` or computed from it, and
**Person** for anything a person entered or decided (profile answers, the
processing time in `processing_times.json`, and the warning thresholds,
which are our product decisions), and **Live** for what was fetched from
a government API just now. No model makes any decision.

## What it deliberately will not do

- It never says "you should" or "we recommend"
- The tool picks an option only when the rules leave exactly one. When
  several keep the student within the rules, it lists them with the figures
  that differ and picks none. An option complies when the comparator finds
  no violation and work can start by the job start the option keeps (work
  can't begin before the EAD is approved). Options with missing data are
  listed as "can't be checked" and never picked
- It never guesses when data is missing; it names what is missing
- Every screen states that this is not legal advice and to confirm with a DSO

## Verifying the rules

Every entry in `rules.json` carries a `verification_status`. To verify one:

1. Open its `source_url`
2. Confirm the number
3. Fill in `source_url` if blank, set `verified_date` to today
4. Change `verification_status` to `VERIFIED`

When you finish, set `_last_reviewed` at the top of `rules.json` to
today's date; the live rule check compares against it.

If a number is wrong, fix it and tell the team. The app recalculates
automatically, since nothing is hard-coded.

**Current status (2026-12-04):** 8 of 29 rules are verified: the 90- and
150-day unemployment limits, the 60-day grace period, the I-765 (initial
and STEM extension) and I-907 fees, the 30-business-day premium processing guarantee, and the rule that
work can't begin before the EAD is approved and its start date arrives. The
processing time is verified too. Everything else still needs checking.
