"""
Checks for a student's own profile (custom_profile.py) and the "not filed yet"
support in the engine and comparator. Run it with:  python test_custom_profile.py

  A. Each demo profile, rebuilt from its own fields, gets its own scenarios_to_test.
  B. Situations with no matching scenarios get none (and STEM-extension students
     don't get the competing-offer set).
  C. Not filed yet: the engine reports the filing window state and days for a
     date before, inside, and after the window, with no filing-date checks.
  D. The DSO recommendation date narrows the filing dates (30-day rule).
  E. file_now vs file_at_window_close: the ESTIMATE moves with the filing date,
     and each is compared with the job start. A closed window can't be evaluated.
  F. "Not sure" E-Verify shows 36 months under yes and 12 under no.
  G. "Not sure" STEM degree, and a searching student with no employer yet.
  H. No requested start date: no crash; scenarios that need it say so.
  I. New output uses no ranking or advice words and no gendered pronoun.
  J. The card starts on the later of the requested start and approval: moving the start to the
     guarantee date is within the rules whatever the approval date, with a range of days; keeping
     the offer date (with premium, or waiting) fails on offer timing, not on unemployment days.
  K. Form guards: days used already over the limit, an offer before the OPT start, and an
     accepted offer with no job start each give a clear "can't be evaluated" or form message.
  L. Premium processing already paid: the guarantee counts from the request date the student
     entered, the fee shows as already paid, the first step states the guarantee date (no
     "Request premium processing"), "Pay for premium processing" isn't offered, and the form
     requires a request date between the filing date and the check date.
  M. "My own situation" says "Check date (today)"; a "not sure" answer that changes
     nothing is recognized, so the page shows one line instead of two identical cards.
  N. Choosing between offers before approval: every scenario uses the later-of card start.
     Pending with normal processing: the later E-Verify offer depends on a window, the earlier
     one fails on offer timing, and "switch later" fails too (its first job starts before
     approval can come). With premium already paid the E-Verify offer is safe. Not filed yet:
     the filing scenarios compare against the earliest offer, with timing results.
None of the checks modifies any file.
"""

import copy
import re
from datetime import date

from action_plan import build_plan
from comparator import compare_scenarios
from custom_profile import (answer_changes_nothing, build_profile, check_answers, pick_scenarios,
                            what_if_unknowns)
from engine import (RuleBook, add_business_days, get_status, load_demo_check_date, load_processing_times,
                    load_profiles, load_rules)

CHECK_DATE = load_demo_check_date()
LINE = "=" * 78
RESULTS = []


def report(title, lines, passed):
    """Print one check and remember whether it passed."""
    print(LINE)
    print(f"CHECK {title}")
    for line in lines:
        print(f"   {line}")
    print(f"   {'PASS' if passed else 'FAIL'}")
    print()
    RESULTS.append(passed)


def student(**changes):
    """A not-yet-filed STEM student, as form answers. Fictional."""
    answers = {
        "degree_level": "masters", "major": "Statistics", "stem_designated": True,
        "program_end_date": "2026-12-18", "opt_type": "initial", "application_status": "not_filed",
        "filed_online": True, "service_center": "Service Center Operations (SCOPS)",
        "opt_requested_start_date": "2027-01-04", "employment_status": "offer_accepted",
        "current_employer": "Northgate Labs", "employer_everify": True, "offer_start_date": "2027-03-01",
    }
    answers.update(changes)
    return answers


def check_presets_rebuild(profiles):
    """A: demo profiles go through build_profile and keep their scenario lists."""
    lines, passed = [], True
    for preset in profiles:
        picked = build_profile(preset, CHECK_DATE)["scenarios_to_test"]
        same = picked == preset["scenarios_to_test"]
        passed &= same
        lines.append(f"{preset['name']}: {picked} {'(same)' if same else '(DIFFERENT: ' + str(preset['scenarios_to_test']) + ')'}")
    report("A: demo profiles rebuilt from their fields get their own scenarios", lines, passed)


def check_no_match_rows():
    """B: combinations without scenarios return an empty list."""
    cases = [("pending", "unemployed", "initial"), ("pending", "employed", "initial"),
             ("approved", "offer_accepted", "initial"), ("approved", "employed", "initial"),
             ("approved", "deciding", "stem_extension"), ("pending", "self_employed", "initial")]
    lines, passed = [], True
    for status, employment, opt_type in cases:
        picked = pick_scenarios({"application_status": status, "employment_status": employment, "opt_type": opt_type})
        passed &= picked == []
        lines.append(f"{status} + {employment} ({opt_type}): {picked}")
    report("B: situations with no matching scenarios get none", lines, passed)


def check_not_filed_windows(rules, processing_times):
    """C: window state and days for dates before, inside, and after the window."""
    profile = build_profile(student(), CHECK_DATE)
    expected = {date(2026, 9, 1): "not open yet", date(2026, 12, 1): "open", date(2027, 3, 1): "closed"}
    lines, passed = [], True
    for on_date, state in expected.items():
        status = get_status(profile, on_date, rules, processing_times)
        window = status["filing_windows"]["initial_opt"]
        passed &= (not status["unhandled_case"] and window["state"] == state
                   and window["filed_on"] is None and "filed_inside_window" not in window
                   and status["opt"]["phase"] == "not filed yet")
        lines.append(f"{on_date}: {window['state']} | {window['summary']}")
    open_window = get_status(profile, date(2026, 12, 1), rules, processing_times)["filing_windows"]["initial_opt"]
    passed &= open_window["calendar_days_left"] == (open_window["closes_on"] - date(2026, 12, 1)).days
    closed = get_status(profile, date(2027, 3, 1), rules, processing_times)
    passed &= any(r["level"] == "VIOLATION" and "filing window has closed" in r["message"] for r in closed["risks"])
    lines.append(f"Closed-window risk present: {passed}")
    report("C: not filed yet -> filing window state and days remaining", lines, passed)


def check_dso_limit(rules, processing_times):
    """D: a DSO recommendation 30 days before the window closes moves the latest filing date earlier."""
    days = rules["initial_opt"]["days_after_dso_recommendation_to_file"]["value"]
    profile = build_profile(student(dso_recommendation_date="2026-12-10"), CHECK_DATE)
    plan = get_status(profile, CHECK_DATE, rules, processing_times)["filing_plan"]
    expected_latest = date(2026, 12, 10).toordinal() + days
    passed = (plan["available"] and plan["earliest"]["filing_date"] == date(2026, 12, 10)
              and plan["latest"]["filing_date"].toordinal() == expected_latest)
    report("D: DSO recommendation date narrows the filing dates", [plan["message"]], passed)


def check_filing_pair(rules, processing_times):
    """E: the two filing dates and their estimates; closed window can't be evaluated."""
    profile = build_profile(student(), CHECK_DATE)
    results = compare_scenarios(profile, profile["scenarios_to_test"], CHECK_DATE, rules, processing_times)["scenarios"]
    now, close = results
    lines = [f"{r['title']}: {r['summary']}" for r in results]
    figures_now, figures_close = now["key_figures"], close["key_figures"]
    filing_gap = (figures_close["filing_date"] - figures_now["filing_date"]).days
    estimate_gap = (figures_close["estimated_approval_date"] - figures_now["estimated_approval_date"]).days
    lines.append(f"Filing dates {filing_gap} days apart; estimates {estimate_gap} days apart")
    passed = (now["evaluable"] and close["evaluable"] and filing_gap > 0 and estimate_gap > 0
              and figures_now["days_vs_offer_start"] is not None
              and any(c["timing"] == "paid when filing" for c in now["costs"]))

    late = compare_scenarios(profile, ["file_now"], date(2027, 3, 1), rules, processing_times)["scenarios"][0]
    lines.append(f"Checked 2027-03-01: {late['summary']}")
    passed &= not late["evaluable"]

    pending = compare_scenarios(next(p for p in load_profiles() if p["id"] == "early_start_date"),
                                ["file_now"], CHECK_DATE, rules, processing_times)["scenarios"][0]
    passed &= not pending["evaluable"]
    report("E: file_now vs file_at_window_close", lines, passed)


def check_everify_unknown(rules, processing_times):
    """F: 'not sure' about the employer's E-Verify status gives 36 under yes and 12 under no."""
    profile = build_profile(student(employer_everify=None), CHECK_DATE)
    comparison = what_if_unknowns(profile, CHECK_DATE, rules, processing_times)
    sides = {side["answer"]: side["total_authorized_months"] for c in comparison for side in c["sides"]}
    initial = rules["initial_opt"]["duration_months"]["value"]
    stem = rules["stem_extension"]["duration_months"]["value"]
    report("F: 'not sure' E-Verify -> both answers shown",
           [f"{c['question']} {[(s['answer'], s['total_authorized_months']) for s in c['sides']]}" for c in comparison],
           sides == {"Yes": initial + stem, "No": initial})


def check_stem_unknown_and_searching(rules, processing_times):
    """G: unknown STEM degree; and a searching student gets the future-employer question."""
    profile = build_profile(student(stem_designated=None), CHECK_DATE)
    status = get_status(profile, CHECK_DATE, rules, processing_times)
    keys = [c["key"] for c in what_if_unknowns(profile, CHECK_DATE, rules, processing_times)]
    lines = [f"Engine eligibility with STEM unknown: {status['stem_extension']['eligible']}", f"Questions: {keys}"]
    passed = isinstance(status["stem_extension"]["eligible"], str) and keys == ["stem_designated"]

    searching = build_profile(student(application_status="pending", application_filed_date="2026-09-29",
                                      employment_status="unemployed"), CHECK_DATE)
    comparison = what_if_unknowns(searching, CHECK_DATE, rules, processing_times)
    lines.append(f"Searching student: {[(c['key'], [s['total_authorized_months'] for s in c['sides']]) for c in comparison]}")
    passed &= [c["key"] for c in comparison] == ["future_employer_everify"]
    passed &= searching.get("current_employer") is None  # the what-if never changes the real profile
    report("G: unknown STEM degree; searching student", lines, passed)


def check_missing_start_date(rules, processing_times):
    """H: pending with no requested start date runs, and the premium scenarios name the gap."""
    arjun = copy.deepcopy(next(p for p in load_profiles() if p["id"] == "early_start_date"))
    arjun["opt_requested_start_date"] = None
    status = get_status(arjun, CHECK_DATE, rules, processing_times)
    results = compare_scenarios(arjun, arjun["scenarios_to_test"], CHECK_DATE, rules, processing_times)["scenarios"]
    lines = [status["opt"]["notes"][0]] + [f"{r['scenario']}: {r['summary']}" for r in results]
    passed = status["opt"]["expiry_date"] is None and all(not r["evaluable"] for r in results)
    report("H: no requested start date", lines, passed)


def check_wording(rules, processing_times):
    """I: no ranking/advice words, no gendered pronouns in the new paths' output."""
    texts = []
    for answers in (student(), student(employer_everify=None), student(stem_designated=None)):
        profile = build_profile(answers, CHECK_DATE)
        texts.append(str(compare_scenarios(profile, profile["scenarios_to_test"], CHECK_DATE, rules, processing_times)))
        texts.append(str(what_if_unknowns(profile, CHECK_DATE, rules, processing_times)))
    sofia = next(p for p in load_profiles() if p["id"] == "unemployment_clock")
    texts.append(str(compare_scenarios(sofia, None, CHECK_DATE, rules, processing_times)))
    words = ["should", "recommend", "best", "better", "optimal", "ideal", "advise", "her", "his", "she", "he"]
    found = sorted({word for word in words for text in texts if re.search(rf"\b{word}\b", text, re.IGNORECASE)})
    report("I: wording", [f"Words searched: {', '.join(words)}", f"Found: {found or 'none'}"], not found)


def check_count_to_work_start(rules, processing_times):
    """J: the count runs from the card start (later of requested start and approval) to the job start."""
    def counts(profile, on_date):
        results = compare_scenarios(profile, ["pay_premium_processing", "premium_plus_short_delay",
                                              "wait_and_risk_offer"], on_date, rules, processing_times)["scenarios"]
        return {r["scenario"]: (r["key_figures"]["timing"]["result"], r["key_figures"]["unemployment_days_min"],
                                r["key_figures"]["unemployment_days_used"]) for r in results}, results

    arjun = next(p for p in load_profiles() if p["id"] == "early_start_date")
    arjun_counts, arjun_results = counts(arjun, CHECK_DATE)
    own = build_profile(student(application_status="pending", application_filed_date="2026-09-29",
                                opt_requested_start_date="2026-12-24", offer_start_date="2027-01-14"),
                        date(2026, 12, 3))
    own_counts, _ = counts(own, date(2026, 12, 3))
    wait = next(r for r in arjun_results if r["scenario"] == "wait_and_risk_offer")
    lines = [f"Arjun: {arjun_counts}", f"Pending, offer 2027-01-14, start 2026-12-24: {own_counts}"]
    passed = (arjun_counts["premium_plus_short_delay"] == ("safe", 0, 9)
              and arjun_counts["pay_premium_processing"][0] == "fails_late"
              and arjun_counts["wait_and_risk_offer"][0] == "fails_late"
              and not any(e["status"] == "violation" for e in wait["events"])
              and own_counts["premium_plus_short_delay"] == ("safe", 0, 26)
              and own_counts["pay_premium_processing"][0] == "fails_late")
    report("J: card starts on the later of the requested start and approval", lines, passed)


def check_guards(rules, processing_times):
    """K: inputs that used to give a misleading result now name the problem."""
    over = build_profile(student(application_status="approved", application_filed_date="2026-03-01",
                                 opt_approved_start_date="2026-06-01", opt_approved_end_date="2027-05-31",
                                 employment_status="unemployed", unemployment_days_used=95,
                                 unemployment_days_as_of="2026-12-01"), CHECK_DATE)
    over_results = compare_scenarios(over, over["scenarios_to_test"], CHECK_DATE, rules, processing_times)["scenarios"]
    early = build_profile(student(application_status="pending", application_filed_date="2026-10-01",
                                  opt_requested_start_date="2027-02-01", offer_start_date="2027-01-10"), CHECK_DATE)
    early_results = {r["scenario"]: r for r in compare_scenarios(early, early["scenarios_to_test"], CHECK_DATE,
                                                                 rules, processing_times)["scenarios"]}
    no_start = check_answers(student(application_status="pending", application_filed_date="2026-10-01",
                                     offer_start_date=None))
    lines = [f"95 days used: {[r['evaluable'] for r in over_results]}",
             f"Offer before OPT start: { {k: r['evaluable'] for k, r in early_results.items()} }",
             f"Accepted offer, no job start: {no_start}"]
    passed = (not any(r["evaluable"] for r in over_results)
              and not early_results["pay_premium_processing"]["evaluable"]
              and not early_results["premium_plus_short_delay"]["evaluable"]
              and early_results["negotiate_later_start"]["evaluable"]
              and any("Job start date is required" in problem for problem in no_start))
    report("K: form guards", lines, passed)


def check_premium_already_paid(rules, processing_times):
    """L: a premium request the student already made is used as entered, not assumed for the check date."""
    requested = date(2026, 11, 17)
    paid = build_profile(student(application_status="pending", application_filed_date="2026-11-10",
                                 opt_requested_start_date="2027-01-05", offer_start_date="2027-01-12",
                                 premium_processing_paid=True, premium_requested_date=requested), CHECK_DATE)
    days = rules["premium_processing"]["guarantee_business_days"]["value"]
    expected = add_business_days(requested, days, RuleBook(rules))["result_date"]
    from_check_date = add_business_days(CHECK_DATE, days, RuleBook(rules))["result_date"]
    status = get_status(paid, CHECK_DATE, rules, processing_times)
    results = compare_scenarios(paid, paid["scenarios_to_test"], CHECK_DATE, rules, processing_times)["scenarios"]
    plan = build_plan(status, results, paid, rules)

    def first(result, kind):
        return next((event["date"] for event in result["events"] if event.get("kind") == kind), None)
    guarantees = {r["scenario"]: first(r, "approval") for r in results}
    request_days = {r["scenario"]: first(r, "premium_requested") for r in results}
    fee_timings = {cost["timing"] for r in results for cost in r["costs"] if "Premium" in cost["item"]}
    step_texts = [item["text"] for item in [plan.get("answer_step")] + plan["steps"] + plan["alternatives"]
                  if item and "text" in item]
    risk = next((r["message"] for r in status["risks"] if r.get("kind") == "pending_offer"), "")

    answers = dict(degree_level="masters", major="Statistics", program_end_date=date(2026, 12, 18),
                   application_status="pending", application_filed_date=date(2026, 11, 10),
                   employment_status="offer_accepted", offer_start_date=date(2027, 1, 12),
                   premium_processing_paid=True)
    missing = check_answers(dict(answers), CHECK_DATE)
    too_late = check_answers(dict(answers, premium_requested_date=date(2026, 12, 5)), CHECK_DATE)
    too_early = check_answers(dict(answers, premium_requested_date=date(2026, 11, 1)), CHECK_DATE)
    fine = check_answers(dict(answers, premium_requested_date=requested), CHECK_DATE)

    lines = [f"Scenarios: {paid['scenarios_to_test']}",
             f"Guarantee dates: {guarantees} (expected {expected}; from the check date it would be {from_check_date})",
             f"Request event dates: {request_days}", f"Premium fee timing: {fee_timings}",
             f"Plan steps: {step_texts}", f"Status message: {risk[:160]}...",
             f"Form: missing={missing} too_late={too_late} too_early={too_early} fine={fine}"]
    passed = (paid["scenarios_to_test"] == ["keep_offer_date_premium_paid", "move_start_to_guarantee"]
              and expected != from_check_date
              and set(guarantees.values()) == {expected}
              and set(request_days.values()) == {requested}
              and fee_timings == {"already paid"}
              and not any(text.startswith("Request premium processing") for text in step_texts)
              and any(text == f"Your premium processing guarantee date is {expected}." for text in step_texts)
              and not any(r["title"] == "Pay for premium processing" for r in results)
              and f"requested on {requested}" in risk and str(expected) in risk and "ESTIMATE" not in risk
              and any("is required" in problem for problem in missing)
              and any("can't be after" in problem for problem in too_late)
              and any("can't be before" in problem for problem in too_early)
              and fine == [])
    report("L: premium processing already paid", lines, passed)


def check_wording_fixes(rules, processing_times):
    """M: own situation says "Check date (today)"; a "not sure" that changes nothing is flagged as such."""
    own = build_profile(student(), CHECK_DATE)
    own_label = next(e["label"] for r in compare_scenarios(own, None, CHECK_DATE, rules, processing_times)["scenarios"]
                     for e in r["events"] if e.get("kind") == "today")
    arjun = next(p for p in load_profiles() if p["id"] == "early_start_date")
    demo_label = next(e["label"] for r in compare_scenarios(arjun, None, CHECK_DATE, rules, processing_times)["scenarios"]
                      for e in r["events"] if e.get("kind") == "today")
    # Not STEM, so the employer's E-Verify answer can't change anything.
    same = what_if_unknowns(build_profile(student(stem_designated=False, employer_everify=None), CHECK_DATE),
                            CHECK_DATE, rules, processing_times)
    differs = what_if_unknowns(build_profile(student(employer_everify=None), CHECK_DATE),
                               CHECK_DATE, rules, processing_times)
    lines = [f"Own situation: {own_label}", f"Demo student: {demo_label}",
             f"Non-STEM, E-Verify not sure: changes nothing = {[answer_changes_nothing(c) for c in same]}",
             f"STEM, E-Verify not sure: changes nothing = {[answer_changes_nothing(c) for c in differs]}"]
    passed = (own_label == "Check date (today)" and demo_label == "Check date (today in this demo)"
              and [answer_changes_nothing(c) for c in same] == [True]
              and [answer_changes_nothing(c) for c in differs] == [False])
    report("M: wording fixes (check date label; a 'not sure' that changes nothing)", lines, passed)


def check_choosing_between_offers(rules, processing_times):
    """N: pending or not filed, choosing between offers: timing results and windows for every scenario."""
    on_date = date(2026, 12, 7)
    offers = [{"employer": "Harbor Labs", "everify": True, "start_date": "2027-06-01"},
              {"employer": "Pier Studio", "everify": False, "start_date": "2027-02-01"}]
    base = dict(application_status="pending", application_filed_date="2026-11-20", program_end_date="2026-12-12",
                opt_requested_start_date="2026-12-20", employment_status="deciding", current_employer=None,
                employer_everify=None, offer_start_date=None, competing_offers=offers)

    def run(answers):
        profile = build_profile(student(**answers), on_date)
        status = get_status(profile, on_date, rules, processing_times)
        results = compare_scenarios(profile, None, on_date, rules, processing_times)["scenarios"]
        return profile, build_plan(status, results, profile, rules), {
            r["scenario"]: r["key_figures"].get("timing") for r in results}

    normal, normal_plan, normal_timing = run(base)
    paid_offers = [dict(offers[0], start_date="2027-01-20"), dict(offers[1], start_date="2027-01-11")]
    paid, paid_plan, paid_timing = run(dict(base, premium_processing_paid=True, premium_requested_date="2026-12-02",
                                            competing_offers=paid_offers))
    not_filed, nf_plan, nf_timing = run(dict(base, application_status="not_filed", application_filed_date=None,
                                             program_end_date="2027-01-29", opt_requested_start_date="2027-02-10",
                                             competing_offers=[dict(offers[0], start_date="2027-07-01"),
                                                               dict(offers[1], start_date="2027-08-02")]))
    everify = normal_timing["accept_everify_employer"]
    lines = [f"Pending, normal: {[(k, t and t['result']) for k, t in normal_timing.items()]}; window "
             f"{everify['window_from']} to {everify['window_to']} | {normal_plan['verdict']}: {normal_plan['answer']}",
             f"Pending, premium paid: {[(k, t and t['result']) for k, t in paid_timing.items()]} | "
             f"{paid_plan['verdict']}: {paid_plan['answer']}",
             f"Not filed: {[(k, t and t['result']) for k, t in nf_timing.items()]} | {nf_plan['answer']}"]
    passed = (everify["result"] == "depends" and str(everify["window_from"]) == "2027-03-03"
              and str(everify["window_to"]) == "2027-05-20"
              and normal_timing["accept_non_everify_employer"]["result"] == "fails_late"
              and normal_timing["switch_employers_later"]["result"] == "fails_late"
              and normal_plan["verdict"] == "depends" and len(normal_plan["depends"]) == 1
              and normal_plan["closing"] == "Talk to your DSO before accepting an offer."
              and len(normal_plan["why_not"]) == 2 and not normal_plan["cannot_check"]
              and paid_timing["accept_everify_employer"]["result"] == "safe"
              and paid_plan["verdict"] == "one" and paid_plan["picked"] == "accept_everify_employer"
              and "whatever the approval date" in paid_plan["answer"]
              and all(timing for timing in nf_timing.values()))
    report("N: choosing between offers before approval", lines, passed)


if __name__ == "__main__":
    rules = load_rules()
    processing_times = load_processing_times()
    profiles = load_profiles()
    check_presets_rebuild(profiles)
    check_no_match_rows()
    check_not_filed_windows(rules, processing_times)
    check_dso_limit(rules, processing_times)
    check_filing_pair(rules, processing_times)
    check_everify_unknown(rules, processing_times)
    check_stem_unknown_and_searching(rules, processing_times)
    check_missing_start_date(rules, processing_times)
    check_wording(rules, processing_times)
    check_count_to_work_start(rules, processing_times)
    check_guards(rules, processing_times)
    check_premium_already_paid(rules, processing_times)
    check_wording_fixes(rules, processing_times)
    check_choosing_between_offers(rules, processing_times)
    print(f"{sum(RESULTS)} of {len(RESULTS)} checks passed")
