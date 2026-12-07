**This tool is not legal advice; confirm with your DSO.**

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
  Moving to May 10 works only if USCIS approves between February 9 and May
  10. His card starts on the later of his requested start and the approval
  date, so an earlier approval puts up to 125 unemployment days against a
  90-day limit.

The path that works whatever the approval date is premium processing plus a
two-day delay: $1780 and at most 9 unemployment days. No student works that out alone, and no existing tool
shows it.

## Quick start

### Copy and paste

For someone who clicked **Code → Download ZIP** on
https://github.com/hydec5ive/opt-simulator and unzipped it onto their
Desktop, so the folder is `opt-simulator-main`. You need Python 3.11 or
newer (see "Step by step" below to check or install it). Paste one block
into a terminal and press Return/Enter.

Mac (Terminal):

    cd ~/Desktop/opt-simulator-main
    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python -m streamlit run app.py --browser.gatherUsageStats false --server.address localhost

Windows (Command Prompt, not PowerShell):

    cd %USERPROFILE%\Desktop\opt-simulator-main
    py -m venv .venv
    .venv\Scripts\activate
    python -m pip install -r requirements.txt
    python -m streamlit run app.py --browser.gatherUsageStats false --server.address localhost

If your Desktop is in OneDrive, the first Windows line is
`cd %USERPROFILE%\OneDrive\Desktop\opt-simulator-main` instead.

Open the address the terminal prints, usually http://localhost:8501.

### Step by step

You need **Python 3.11 or newer** (Streamlit 1.67 requires it; we use
3.12). Check with `python3 --version` on a Mac or `py --version` on
Windows. If you don't have it, install it from https://www.python.org/downloads/
(on Windows, tick "Add python.exe to PATH" in the installer).

**1. Get the code.** Either click **Code → Download ZIP** on
https://github.com/hydec5ive/opt-simulator and unzip it (the folder is
called `opt-simulator-main`), or run:

    git clone https://github.com/hydec5ive/opt-simulator.git

(this makes a folder called `opt-simulator`).

**2. Create a virtual environment and install.** Open a terminal **inside
the project folder**: `opt-simulator-main` if you downloaded the ZIP,
`opt-simulator` if you cloned. On a Mac, open Terminal, type `cd ` (with a
space), drag the folder onto the window and press Return. On Windows, open
the folder in File Explorer, click the address bar, type `cmd` and press
Enter; Command Prompt opens in that folder. Then:

Mac (Terminal):

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt

Windows (Command Prompt):

    py -m venv .venv
    .venv\Scripts\activate
    python -m pip install -r requirements.txt

**3. Run it** (the virtual environment must be active; your prompt starts
with `(.venv)`):

    python -m streamlit run app.py --browser.gatherUsageStats false --server.address localhost

Open http://localhost:8501 in your browser (the terminal prints the
address; use that one if it differs). To stop the app, press **Ctrl+C** in
the terminal.

Next time, only activate and run: open a terminal in the project folder,
run `source .venv/bin/activate` (Mac) or `.venv\Scripts\activate`
(Windows), then the `python -m streamlit run ...` command.

### Troubleshooting

- **"command not found" or "is not recognized"**: on a Mac use `python3`
  (not `python`) to create the environment; on Windows use `py`. For
  `streamlit: command not found`, use `python -m streamlit ...` as written
  above, with the virtual environment active.
- **Windows PowerShell: "running scripts is disabled on this system"**
  when activating: the steps above use Command Prompt, where this doesn't
  happen. To stay in PowerShell, run
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then
  activate again.
- **Port 8501 is already in use** (another copy of the app is running):
  Streamlit doesn't stop; it quietly starts on the next free port and
  prints it, e.g. `URL: http://localhost:8502`. Open the address the
  terminal shows. http://localhost:8501 would show the other copy. To
  choose the port yourself, add `--server.port 8502` to the run command
  and open http://localhost:8502; if that port is taken too, Streamlit
  stops with "Port 8502 is not available", so try another number.
- **After pulling new code**: stop the app with Ctrl+C and start it again.
  Streamlit reloads `app.py` by itself but not the other files, so an old
  copy can show old results or an error. If `requirements.txt` changed,
  run `python -m pip install -r requirements.txt` again first.

### What the run flags do

Both flags stop Streamlit itself from contacting the internet. The app
then makes exactly two read-only public queries, for the live rule check:
the eCFR (latest amendment date of 8 CFR 214.2) and the Federal Register
(newest five DHS documents mentioning "optional practical training"). The
queries are fixed text and send nothing a student enters. They time out
after 5 seconds; if they fail, the app shows the last saved check and
everything else works offline.

## How to use it

1. Under **Whose situation?**, pick **A demo student** (then choose one
   from the list) or **My own situation** (then fill in the form).
2. Read **Your answer** first: which option keeps you within the rules,
   and the steps with their dates.
3. Open **Compare all options** to see why: every option side by side,
   with the figures that differ.
4. Turn on **Show sources and verification** to see where each number
   comes from.
5. In **My own situation**, use **Clear my answers** to start over with a
   new student.

Demo students use a fixed scenario date (set in `profiles.json`, editable
on the page), so their results never change. **My own situation** uses
today's date: the **As of [date]** button next to **Clear my answers**
shows it. Click it and pick another date to plan ahead.

## Live rule check

The box at the top compares those two queries with the date in
`rules.json` → `_last_reviewed`, which a person sets after verifying the
rules (it covers only the entries marked `VERIFIED`; the box shows how
many, e.g. "27 of 31 rules checked by a person so far").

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
| `profiles.json` | Five demo students, each exercising a different use case |
| `custom_profile.py` | Turns a student's own answers into a profile, picks the scenarios that fit, and shows what each "not sure" answer changes |
| `engine.py` | Where a student stands today: dates, unemployment days, eligibility, risks |
| `comparator.py` | What happens under each scenario, with timelines and itemized costs |
| `live_check.py` | The live rule check: two fixed, read-only government queries, the cache file, and the green/amber decision. Nothing else reads it |
| `timeline_bar.py` | Draws each scenario's short timeline bar (today, job start, approval, and the stretch that overshoots), all on one scale per student |
| `action_plan.py` | The answer card at the top of the results: which options keep the student within the rules, numbered steps with dates and fees, and why the others don't. Computes nothing new |
| `app.py` | The Streamlit interface. Section 2 opens with the answer card. Section 3, "Compare all options" (collapsed), has a timelines panel (one bar per option on the same calendar, with a "How to read them" key), a comparison table (options as columns, only the figures that differ as rows) and option-detail tabs (each option's outcome, dated events, authorized months, costs and notes) |
| `requirements.txt` | The one package the app needs, pinned to the version we test with (`streamlit==1.67.0`). Install with `python -m pip install -r requirements.txt` |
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

**Current status (2026-12-07):** 27 of 31 rules are verified, and so is
the processing time in `processing_times.json`. Four are left:

- `initial_opt.requested_start_earliest_days_after_program_end` (1: a
  post-completion OPT start must be after the program end date). Several
  university international offices state this, but we haven't found a
  government page that says it yet. (The other end of the range, no later
  than 60 days after the program end, is verified against the USCIS Policy
  Manual.)

The other three can't be checked against a government page:

- `initial_opt.unemployment_count_as_of_date_required`: not a government
  rule but our own data requirement. The tool needs the date an
  unemployment count was taken so it can carry the count forward.
- `fees.typical_dso_service_fee_range`: each school sets its own DSO fee,
  so there is no government figure. Treat it as an estimate.
- `employment_rules.unpaid_work_can_count`: the answer depends on the case
  and differs between initial OPT and the STEM extension, so there is no
  single rule to confirm. The tool sends these cases to the DSO.
