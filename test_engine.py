"""
Runs the status engine on every demo profile and prints the results so a
person can check them by eye. Run it with:  python test_engine.py

It also runs seven quick checks:
  A. Changing a value in rules.json (in memory only) changes the result.
  B. A profile in a rules_not_modeled situation gets the unhandled_case message.
  C. An offer that starts before the card start date gets the
     "premium processing cannot help" message.
  D. An unemployed student's count is projected forward from unemployment_days_as_of.
  E. The STEM filing window warns when it is about to close.
  F. The processing-time estimate is labeled, dated, and carries the USCIS
     caveat; an empty value fails gracefully; nothing says "will be approved".
  G. The two added demo students: Amara breaks only the unemployment limit;
     Tomas breaks no rule and his filing window is open.
None of the checks modifies any file.
"""

import copy
from datetime import date

from engine import get_status, load_demo_check_date, load_processing_times, load_profiles, load_rules

# The date every profile is checked on: demo_check_date in profiles.json.
CHECK_DATE = load_demo_check_date()

LINE = "=" * 78


def print_status(status):
    """Print one student's status in a readable layout."""
    print(LINE)
    print(f"{status['student']}  (profile: {status['profile_id']})   checked on {status['checked_on']}")
    print(LINE)

    if status["unhandled_case"]:
        print("UNHANDLED CASE")
        for reason in status["unhandled_reasons"]:
            print(f"  - {reason}")
        print(f"  {status['message']}")
        print()
        return

    opt = status["opt"]
    expiry_label = "Expected OPT expiry" if opt["expiry_is_expected"] else "OPT expiry"
    print("1. OPT DATES")
    print(f"   Phase:                {opt['phase']}")
    print(f"   Start date:           {opt['start_date']}")
    print(f"   {expiry_label + ':':<22}{opt['expiry_date']}  "
          f"({opt['calendar_days_until_expiry']} calendar days away)")
    print(f"   Grace period ends:    {opt['grace_period_end_date']}")
    for note in opt["notes"]:
        print(f"   Note: {note}")
    estimate = status["normal_processing_estimate"]
    if estimate["applies"]:
        print(f"   Normal processing:    {estimate['message']}")

    unemployment = status["unemployment"]
    print(f"\n2. UNEMPLOYMENT DAYS ({unemployment['day_type']})")
    print(f"   Recorded:             {unemployment['unemployment_days_used_as_recorded']} "
          f"as of {unemployment['unemployment_days_as_of']}")
    print(f"   Limit:                {unemployment['unemployment_days_limit']}")
    print(f"   Used:                 {unemployment['unemployment_days_used']}")
    print(f"   Remaining:            {unemployment['unemployment_days_remaining']}")
    print(f"   Clock running now:    {'yes' if unemployment['clock_running'] else 'no'}")
    if unemployment["limit_reached_on_if_still_unemployed"]:
        print(f"   Limit reached on:     {unemployment['limit_reached_on_if_still_unemployed']} "
              f"(if still unemployed)")
    for note in unemployment["notes"]:
        print(f"   Note: {note}")

    stem = status["stem_extension"]
    print("\n3. STEM EXTENSION")
    print(f"   Eligible:             {stem['eligible']}")
    for reason in stem["reasons"]:
        print(f"   - {reason}")

    windows = status["filing_windows"]
    print("\n4. FILING WINDOWS")
    print(f"   Initial OPT:          {windows['initial_opt']['summary']}")
    if windows["initial_opt"].get("filing_note"):
        print(f"                         {windows['initial_opt']['filing_note']}")
    print(f"   STEM extension:       {windows['stem_extension']['summary']}")

    print("\n5. RISKS AND VIOLATIONS")
    if not status["risks"]:
        print("   None found.")
    for risk in status["risks"]:
        print(f"   [{risk['level']}] {risk['message']}")

    print(f"\n   Rules used that are not yet VERIFIED: {len(status['unverified_rules_used'])}")
    print(f"\n   {status['disclaimer']}")
    print()


def check_rules_drive_results(rules, profiles):
    """Check A: change one value in rules.json (in memory) and show the result changes."""
    sofia = next(profile for profile in profiles if profile["id"] == "unemployment_clock")
    edited_rules = copy.deepcopy(rules)
    original_limit = rules["initial_opt"]["unemployment_days_limit"]["value"]
    edited_rules["initial_opt"]["unemployment_days_limit"]["value"] = original_limit + 10

    before = get_status(sofia, CHECK_DATE, rules)["unemployment"]["unemployment_days_remaining"]
    after = get_status(sofia, CHECK_DATE, edited_rules)["unemployment"]["unemployment_days_remaining"]
    print(LINE)
    print("CHECK A: rules.json drives the numbers")
    print(f"   unemployment_days_limit {original_limit} -> remaining for Sofia: {before}")
    print(f"   unemployment_days_limit {original_limit + 10} -> remaining for Sofia: {after}")
    print(f"   {'PASS' if after == before + 10 else 'FAIL'}")
    print()


def check_unhandled_case(rules, profiles):
    """Check B: a pre-completion OPT profile must get the unhandled_case message."""
    test_profile = copy.deepcopy(profiles[0])
    test_profile["opt_type"] = "pre_completion"
    status = get_status(test_profile, CHECK_DATE, rules)
    expected_message = rules["disclaimers"]["unhandled_case"]
    print(LINE)
    print("CHECK B: unmodeled situation returns the unhandled_case disclaimer")
    print(f"   Test profile: copy of {test_profile['name']} with opt_type = 'pre_completion'")
    print(f"   Returned: {status.get('message')}")
    print(f"   {'PASS' if status['unhandled_case'] and status['message'] == expected_message else 'FAIL'}")
    print()


def check_premium_cannot_help_message(rules, profiles):
    """Check C: an offer before the card start date must say premium processing can't help."""
    test_profile = copy.deepcopy(next(p for p in profiles if p["id"] == "early_start_date"))
    test_profile["offer_start_date"] = "2027-01-02"  # before the 2027-01-05 requested start
    status = get_status(test_profile, CHECK_DATE, rules)
    found = [risk["message"] for risk in status["risks"] if "PREMIUM PROCESSING CANNOT HELP" in risk["message"]]
    print(LINE)
    print("CHECK C: offer before card start date -> 'premium processing cannot help'")
    print(f"   Test profile: copy of {test_profile['name']} with offer_start_date = 2027-01-02")
    for message in found:
        print(f"   Returned: {message}")
    print(f"   {'PASS' if found else 'FAIL'}")
    print()


def check_unemployment_projection(rules, profiles):
    """Check D: Sofia's count moves forward one calendar day per day she stays unemployed."""
    sofia = next(profile for profile in profiles if profile["id"] == "unemployment_clock")
    later_date = date(2026, 12, 15)
    unemployment = get_status(sofia, later_date, rules)["unemployment"]
    expected_used = sofia["unemployment_days_used"] + (later_date - date.fromisoformat(sofia["unemployment_days_as_of"])).days
    print(LINE)
    print(f"CHECK D: Sofia checked on {later_date} instead of {CHECK_DATE}")
    print(f"   Used: {unemployment['unemployment_days_used']}   Remaining: "
          f"{unemployment['unemployment_days_remaining']}   Limit reached on: "
          f"{unemployment['limit_reached_on_if_still_unemployed']}")
    risk_levels = [risk["level"] for risk in get_status(sofia, later_date, rules)["risks"]]
    print(f"   Risk levels: {risk_levels}")
    print(f"   {'PASS' if unemployment['unemployment_days_used'] == expected_used else 'FAIL'}")
    print()


def check_stem_window_closing_warning(rules, profiles):
    """Check E: Daniel checked shortly before his OPT expiry gets a STEM window closing warning."""
    daniel = next(profile for profile in profiles if profile["id"] == "everify_choice")
    late_date = date(2027, 12, 15)
    status = get_status(daniel, late_date, rules)
    found = [risk for risk in status["risks"] if "STEM extension filing window closes" in risk["message"]]
    print(LINE)
    print(f"CHECK E: Daniel checked on {late_date}")
    print(f"   STEM window: {status['filing_windows']['stem_extension']['summary']}")
    for risk in found:
        print(f"   Returned: [{risk['level']}] {risk['message']}")
    print(f"   {'PASS' if found else 'FAIL'}")
    print()


def check_processing_estimate_wording(rules, profiles):
    """Check F: the real estimate is labeled, dated, and carries the caveat; an empty value fails gracefully."""
    arjun = next(profile for profile in profiles if profile["id"] == "early_start_date")
    processing_times = load_processing_times()
    caveat = processing_times["_uscis_caveat"]
    estimate = get_status(arjun, CHECK_DATE, rules, processing_times)["normal_processing_estimate"]
    labeled_ok = (estimate["available"] and "ESTIMATE" in estimate["message"]
                  and processing_times["looked_up_date"] in estimate["message"]
                  and caveat in estimate["message"])

    # Empty-value path: blank out months_estimate in memory only.
    emptied = copy.deepcopy(processing_times)
    for center in emptied["service_centers"].values():
        center["months_estimate"] = None
    empty_estimate = get_status(arjun, CHECK_DATE, rules, emptied)["normal_processing_estimate"]
    empty_ok = (not empty_estimate["available"] and empty_estimate["estimated_approval_date"] is None
                and "not been entered yet" in empty_estimate["message"])

    # Wording rule: no output anywhere may promise an approval date.
    all_text = str([get_status(profile, CHECK_DATE, rules, processing_times) for profile in profiles])
    no_promise = "will be approved" not in all_text.lower()

    print(LINE)
    print("CHECK F: processing-time estimate wording")
    print(f"   Labeled ESTIMATE, shows looked_up_date, carries caveat:  {'PASS' if labeled_ok else 'FAIL'}")
    print(f"   Empty months_estimate -> 'not entered yet', no date:      {'PASS' if empty_ok else 'FAIL'}")
    print(f"   No output says 'will be approved':                        {'PASS' if no_promise else 'FAIL'}")
    print()


def check_new_demo_students(rules, profiles):
    """Check G: Amara has exactly one VIOLATION (over the limit); Tomas has none and an open window."""
    processing_times = load_processing_times()
    by_id = {profile["id"]: profile for profile in profiles}
    amara = get_status(by_id["over_unemployment_limit"], CHECK_DATE, rules, processing_times)
    tomas = get_status(by_id["not_filed_yet"], CHECK_DATE, rules, processing_times)
    amara_violations = [risk for risk in amara["risks"] if risk["level"] == "VIOLATION"]
    tomas_violations = [risk for risk in tomas["risks"] if risk["level"] == "VIOLATION"]
    window = tomas["filing_windows"]["initial_opt"]
    plan = tomas["filing_plan"]
    amara_ok = ([risk["kind"] for risk in amara_violations] == ["unemployment_over_limit"]
                and amara["unemployment"]["unemployment_days_used"] == 97)
    tomas_ok = (not tomas_violations and window["state"] == "open" and str(window["closes_on"]) == "2027-04-27"
                and plan["available"] and str(plan["earliest"]["filing_date"]) == "2026-12-01"
                and str(plan["latest"]["filing_date"]) == "2027-04-27")
    print(LINE)
    print("CHECK G: the two added demo students")
    print(f"   Amara violations: {[risk['message'] for risk in amara_violations]}")
    print(f"   Tomas violations: {[risk['message'] for risk in tomas_violations] or 'none'}; window {window['summary']}")
    print(f"   Tomas filing plan: {plan['message']}")
    print(f"   {'PASS' if amara_ok and tomas_ok else 'FAIL'}")
    print()


if __name__ == "__main__":
    rules = load_rules()
    profiles = load_profiles()

    for profile in profiles:
        print_status(get_status(profile, CHECK_DATE, rules))

    check_rules_drive_results(rules, profiles)
    check_unhandled_case(rules, profiles)
    check_premium_cannot_help_message(rules, profiles)
    check_unemployment_projection(rules, profiles)
    check_stem_window_closing_warning(rules, profiles)
    check_processing_estimate_wording(rules, profiles)
    check_new_demo_students(rules, profiles)
