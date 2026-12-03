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

Both flags keep the app offline. Without them Streamlit contacts the
internet at startup.

## How it's built

| File | What it does |
|---|---|
| `rules.json` | Every OPT rule, fee and deadline, each with a source URL and verification status. **No rule is hard-coded in the code.** Change a number here and the app's answers change. |
| `processing_times.json` | USCIS processing time, entered by hand. Their API blocks automated requests, so we chose verified manual entry over scraping. |
| `profiles.json` | Three demo students, each exercising a different use case |
| `custom_profile.py` | Turns a student's own answers into a profile, picks the scenarios that fit, and shows what each "not sure" answer changes |
| `engine.py` | Where a student stands today: dates, unemployment days, eligibility, risks |
| `comparator.py` | What happens under each scenario, with timelines and itemized costs |
| `app.py` | The Streamlit interface |
| `test_engine.py`, `test_comparator.py`, `test_custom_profile.py` | Run these to check the logic without the UI |
| `README_DATA.md` | How to look up and update the processing time |

## What it deliberately will not do

- It never says "you should" or "we recommend"
- It never ranks the scenarios or marks one as best
- It never guesses when data is missing; it names what is missing
- Every screen states that this is not legal advice and to confirm with a DSO

## Verifying the rules

Every entry in `rules.json` carries a `verification_status`. To verify one:

1. Open its `source_url`
2. Confirm the number
3. Fill in `source_url` if blank, set `verified_date` to today
4. Change `verification_status` to `VERIFIED`

If a number is wrong, fix it and tell the team. The app recalculates
automatically, since nothing is hard-coded.

**Current status:** only the processing time is verified. Everything else
needs checking before the demo.
