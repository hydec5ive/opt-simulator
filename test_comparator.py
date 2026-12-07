"""
Runs the scenario comparator for each demo profile against its own
scenarios_to_test, and prints the timelines side by side in plain text.
Run it with:  python test_comparator.py

For each profile it prints:
  1. A side-by-side table: one column per scenario, one row per date.
  2. Total authorized months, itemized costs, and the one-line summary.
  3. Full details for each scenario (event explanations, notes, missing data).
At the end it checks that no output ranks scenarios or tells the student what
to do (no "should", "recommend", "best", and similar words).
"""

import copy
import re
import textwrap
from itertools import zip_longest

from comparator import compare_scenarios
from engine import load_processing_times, load_profiles

COLUMN_WIDTH = 30     # characters per scenario column (display only)
LABEL_WIDTH = 12      # characters for the left-hand date / row label column
STATUS_MARKERS = {"ok": "ok", "warning": "WARN", "violation": "VIOLATION"}
WORDS_NOT_ALLOWED = r"\b(should|recommend\w*|best|better|optimal|ideal|advise\w*)\b"


def wrap_cell(text):
    """Wrap one cell's text to the column width; an empty cell becomes one blank line."""
    return textwrap.wrap(text, COLUMN_WIDTH) or [""]


def print_row(row_label, cells):
    """Print one table row: a left label and one wrapped cell per scenario column."""
    wrapped_cells = [wrap_cell(cell) for cell in cells]
    for line_number, line_parts in enumerate(zip_longest(*wrapped_cells, fillvalue="")):
        left = row_label if line_number == 0 else ""
        print(f"{left:<{LABEL_WIDTH}}| " + " | ".join(f"{part:<{COLUMN_WIDTH}}" for part in line_parts))


def print_divider(column_count):
    """Print a horizontal line across the table."""
    print("-" * LABEL_WIDTH + "+" + "+".join("-" * (COLUMN_WIDTH + 2) for _ in range(column_count)))


def format_cost(cost):
    """Format one cost line, e.g. '$1780 Premium processing fee (I-907), added'."""
    if cost["amount_usd"] is None:
        return f"? {cost['item']} ({cost['source']})"
    timing = "already paid" if cost["timing"] == "already paid" else "added"
    return f"${cost['amount_usd']} {cost['item']}, {timing}"


def print_side_by_side(comparison):
    """Print every scenario for one student as columns, with one row per date."""
    scenarios = comparison["scenarios"]
    print("=" * (LABEL_WIDTH + (COLUMN_WIDTH + 3) * len(scenarios)))
    print(f"{comparison['student']}   (checked on {comparison['checked_on']})")
    print("=" * (LABEL_WIDTH + (COLUMN_WIDTH + 3) * len(scenarios)))
    print_row("", [scenario["title"] for scenario in scenarios])
    print_divider(len(scenarios))

    all_dates = sorted({event["date"] for scenario in scenarios for event in scenario["events"]})
    for event_date in all_dates:
        cells = []
        for scenario in scenarios:
            labels = [f"[{STATUS_MARKERS[event['status']]}] {event['label']}"
                      for event in scenario["events"] if event["date"] == event_date]
            cells.append("; ".join(labels))
        print_row(str(event_date), cells)
    print_divider(len(scenarios))

    print_row("Months", [f"{s['total_authorized_months']} ({s['months_explanation']})"
                         if s["evaluable"] else "n/a" for s in scenarios])
    print_divider(len(scenarios))
    cost_lines = [[format_cost(cost) for cost in s["costs"]] or ["n/a"] for s in scenarios]
    for line_number, line_parts in enumerate(zip_longest(*cost_lines, fillvalue="")):
        print_row("Costs" if line_number == 0 else "", list(line_parts))
    print_divider(len(scenarios))
    print_row("Summary", [s["summary"] for s in scenarios])
    print()


def print_details(comparison):
    """Print each scenario's events with their explanations, then notes and missing data."""
    for scenario in comparison["scenarios"]:
        print(f"--- {comparison['student']}: {scenario['title']} ({scenario['scenario']})")
        if not scenario["evaluable"]:
            print(f"    CAN'T BE EVALUATED. {scenario['summary']}")
            print()
            continue
        for event in scenario["events"]:
            print(f"    {event['date']}  [{STATUS_MARKERS[event['status']]:<9}] {event['label']}")
            if event["detail"]:
                for line in textwrap.wrap(event["detail"], 90):
                    print(f"                             {line}")
        print("    Costs (itemized):")
        for cost in scenario["costs"]:
            amount = f"${cost['amount_usd']}" if cost["amount_usd"] is not None else "MISSING"
            print(f"      {amount:>8}  {cost['item']}  [{cost['timing']}]  ({cost['source']}, "
                  f"{cost['verification_status']})")
        for note in scenario["notes"]:
            print(f"    Note: {note}")
        print(f"    Summary: {scenario['summary']}")
        print()


def check_neutral_wording(comparisons):
    """Check that nothing in the comparator output ranks scenarios or gives advice."""
    # "DSO / OPT recommendation" (and "No recommendation date") name a SEVIS step, not advice.
    all_text = re.sub(r"\b(DSO|OPT|No) recommendation", "", str(comparisons))
    found = sorted(set(match.lower() for match in re.findall(WORDS_NOT_ALLOWED, all_text, re.IGNORECASE)))
    print("=" * 78)
    print("CHECK: comparator output uses no ranking or advice words")
    print(f"   Words searched: should, recommend, best, better, optimal, ideal, advise")
    print(f"   Found: {found if found else 'none'}")
    print(f"   {'PASS' if not found else 'FAIL'}")


def check_missing_data_is_named():
    """Check: with the processing time blanked (in memory), scenarios that need it name it as missing."""
    arjun = next(profile for profile in load_profiles() if profile["id"] == "early_start_date")
    blank_times = copy.deepcopy(load_processing_times())
    for center in blank_times["service_centers"].values():
        center["months_estimate"] = None
    comparison = compare_scenarios(arjun, processing_times=blank_times)
    print("=" * 78)
    print("CHECK: blank processing time -> scenarios that need it name the missing data")
    all_ok = True
    for scenario in comparison["scenarios"]:
        needs_estimate = scenario["scenario"] in ("negotiate_later_start", "wait_and_risk_offer")
        ok = (not scenario["evaluable"]) if needs_estimate else scenario["evaluable"]
        all_ok = all_ok and ok
        print(f"   {scenario['scenario']:<26} evaluable={scenario['evaluable']!s:<5}  {scenario['summary'][:110]}")
    print(f"   {'PASS' if all_ok else 'FAIL'}")
    print()


def check_switch_with_test_dates():
    """Check: Daniel's switch scenario with TEST switch dates (not from any profile) gives the right gap."""
    daniel = next(profile for profile in load_profiles() if profile["id"] == "everify_choice")
    # TEST INPUT ONLY: example dates to check the arithmetic. Not real plans, not saved anywhere.
    test_cases = [
        ({"last_day_at_first_employer": "2027-09-30", "new_employer_start_date": "2027-11-01"}, 31),
        ({"last_day_at_first_employer": "2027-09-30", "new_employer_start_date": "2028-01-10"}, 101),
    ]
    print("=" * 78)
    print("CHECK: switch_employers_later with TEST switch dates (example inputs, not profile data)")
    all_ok = True
    for options, expected_gap in test_cases:
        result = compare_scenarios(daniel, ["switch_employers_later"],
                                   scenario_options={"switch_employers_later": options})["scenarios"][0]
        ok = f"costs {expected_gap} unemployment days" in result["summary"]
        all_ok = all_ok and ok
        print(f"   last day {options['last_day_at_first_employer']}, new start {options['new_employer_start_date']}:")
        print(f"      {result['summary']}")
    print(f"   {'PASS' if all_ok else 'FAIL'}")
    print()


def check_negotiate_window():
    """Check: Arjun's negotiate scenario depends on approval timing (window 2027-02-09 to 2027-05-10), no violation."""
    arjun = next(profile for profile in load_profiles() if profile["id"] == "early_start_date")
    result = compare_scenarios(arjun, ["negotiate_later_start"])["scenarios"][0]
    timing = result["key_figures"]["timing"]
    has_violation = any(event["status"] == "violation" for event in result["events"])
    ok = (timing["result"] == "depends" and str(timing["window_from"]) == "2027-02-09"
          and str(timing["window_to"]) == "2027-05-10" and not has_violation
          and "only if approval comes between 2027-02-09 and 2027-05-10" in result["summary"]
          and any(event.get("kind") == "approval_window_opens" for event in result["events"]))
    print("=" * 78)
    print("CHECK: negotiate_later_start depends on when USCIS acts")
    print(f"   Timing: {timing['result']}, window {timing['window_from']} to {timing['window_to']}; "
          f"violation event present: {has_violation}")
    print(f"   Summary: {result['summary']}")
    print(f"   {'PASS' if ok else 'FAIL'}")
    print()


def check_new_demo_students():
    """Check: Tomas compares filing now with the last day; Amara's options name the over-limit count."""
    by_id = {profile["id"]: profile for profile in load_profiles()}
    tomas = {s["scenario"]: s for s in compare_scenarios(by_id["not_filed_yet"])["scenarios"]}
    amara = compare_scenarios(by_id["over_unemployment_limit"])["scenarios"]
    now, last = tomas["file_now"], tomas["file_at_window_close"]
    tomas_ok = (now["evaluable"] and last["evaluable"]
                and str(now["key_figures"]["filing_date"]) == "2026-12-01"
                and str(last["key_figures"]["filing_date"]) == "2027-04-27"
                and not any(e["status"] == "violation" for e in now["events"])
                and now["key_figures"]["timing"]["result"] == "safe"
                and last["key_figures"]["timing"]["result"] == "fails_late"
                and not any(e["status"] == "violation" for e in last["events"]))
    amara_ok = all(not s["evaluable"] and "over the 90-day limit" in str(s["missing_data"]) for s in amara)
    print("=" * 78)
    print("CHECK: the two added demo students")
    print(f"   Tomas file_now: {now['summary']}")
    print(f"   Tomas file_at_window_close: {last['summary']}")
    print(f"   Amara: {[s['missing_data'] for s in amara]}")
    print(f"   {'PASS' if tomas_ok and amara_ok else 'FAIL'}")
    print()


if __name__ == "__main__":
    comparisons = []
    for profile in load_profiles():
        comparison = compare_scenarios(profile)  # uses demo_check_date and the profile's scenarios_to_test
        comparisons.append(comparison)
        print_side_by_side(comparison)
        print_details(comparison)
    check_missing_data_is_named()
    check_switch_with_test_dates()
    check_negotiate_window()
    check_neutral_wording(comparisons)
    check_new_demo_students()
