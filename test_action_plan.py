"""
Checks for the answer card (action_plan.py). Run it with:  python test_action_plan.py

  A. Each demo student gets the expected verdict: Arjun one (premium + short delay),
     Sofia several (merged: same dates and figures), Daniel several (plus one that
     can't be checked).
  B. No advice words anywhere in any card.
  C. It never picks when two or more options comply (real results, and Arjun's results
     with "Negotiate a later start" marked safe by hand).
  D. Every card ends with the DSO line (the "as soon as possible" one when no option keeps the
     student within the rules, the "before accepting an offer" one when options depend on when
     USCIS acts); every step names a rule or a Person source.
  E. The none, cannot_work_out and no_decision cases, and the violation card: when the engine
     already finds a violation, the card leads with it and has no steps, with or without
     comparisons.
  F. Each step is one sentence; Arjun's caveats carry the card-start (later of the requested
     start and approval) and request-for-evidence notes; fees have no comma; Sofia's card (already working on OPT)
     has no EAD-arrival note.
  G. Sofia's identical options read as one answer with no mention of options; Daniel's
     list shows only the fee that differs.
  H. The matrix and the card share one check: "Pay for premium processing" is not within
     the rules, with the card's reason.
  I. The two added students: Amara's red card; Tomas files now (13 to 49 unemployment days).
  J. Approval timing: Arjun's "Negotiate a later start" depends on when USCIS acts (window
     2027-02-09 to 2027-05-10, both caveats); "Pay for premium processing" says it works only if
     USCIS acts by 2027-01-12; "Wait" fails on offer timing; with no safe option the card says so;
     "whatever the approval date" appears only for applications not approved yet.
None of the checks modifies any file.
"""

import copy
import re

from action_plan import CLOSING, CLOSING_DEPENDS, CLOSING_NO_OPTION, NO_OPTION_VERDICTS, assess, build_plan
from comparator import compare_scenarios
from engine import get_status, load_demo_check_date, load_processing_times, load_profiles, load_rules

CHECK_DATE = load_demo_check_date()
RULES, TIMES = load_rules(), load_processing_times()
PROFILES = {profile["id"]: profile for profile in load_profiles()}
ADVICE = re.compile(r"\b(should|recommend\w*|best|advis\w*|ideal|optimal|better option)\b", re.IGNORECASE)
RESULTS = []


def report(title, lines, passed):
    print("=" * 78)
    print(f"CHECK {title}")
    for line in lines:
        print(f"   {line}")
    print(f"   {'PASS' if passed else 'FAIL'}\n")
    RESULTS.append(passed)


def run(profile):
    status = get_status(profile, CHECK_DATE, RULES, TIMES)
    results = compare_scenarios(profile, None, CHECK_DATE, RULES, TIMES)["scenarios"]
    return status, results


def card(profile_id):
    profile = PROFILES[profile_id]
    status, results = run(profile)
    return build_plan(status, results, profile, RULES)


def items(plan):
    found = [item for key in ("steps", "alternatives", "why_not", "cannot_check") for item in plan[key]]
    return found + ([plan["answer_step"]] if plan["answer_step"] else [])


def all_text(plan):
    parts = [plan["answer"], plan["closing"]] + plan["merged"]
    for item in items(plan):
        parts += [item["text"]] + item.get("caveats", [])
    return parts


def variant_cards():
    """Demo cards plus a few changed profiles, for the wording checks."""
    cards = {profile_id: card(profile_id) for profile_id in PROFILES}
    changes = {"arjun_offer_in_march": ("early_start_date", {"offer_start_date": "2027-03-15"}),
               "sofia_over_limit": ("unemployment_clock", {"unemployment_days_used": 95}),
               "daniel_later_offers": ("everify_choice", {})}
    for name, (profile_id, change) in changes.items():
        profile = copy.deepcopy(PROFILES[profile_id])
        profile.update(change)
        if name == "daniel_later_offers":
            for offer in profile["competing_offers"]:
                offer["start_date"] = "2027-06-01"
        status, results = run(profile)
        cards[name] = build_plan(status, results, profile, RULES)
    return cards


def check_verdicts():
    arjun, sofia, daniel = card("early_start_date"), card("unemployment_clock"), card("everify_choice")
    lines = [f"Arjun: {arjun['verdict']}, picked {arjun['picked']} | {arjun['answer']}",
             f"Sofia: {sofia['verdict']}, merged {sofia['merged']} | {sofia['answer']}",
             f"Daniel: {daniel['verdict']}, {len(daniel['alternatives'])} listed, "
             f"{len(daniel['cannot_check'])} can't be checked | {daniel['answer']}"]
    passed = (arjun["verdict"] == "one" and arjun["picked"] == "premium_plus_short_delay"
              and len(arjun["why_not"]) == 2 and len(arjun["depends"]) == 1
              and sofia["verdict"] == "several" and sofia["picked"] is None and len(sofia["merged"]) == 2
              and len(sofia["why_not"]) == 1
              and daniel["verdict"] == "several" and daniel["picked"] is None
              and len(daniel["alternatives"]) == 2 and len(daniel["cannot_check"]) == 1)
    report("A: expected verdict per demo student", lines, passed)


def check_advice_words():
    hits = [(name, text) for name, plan in variant_cards().items() for text in all_text(plan) if ADVICE.search(text)]
    report("B: no advice words", [f"Cards checked: {len(variant_cards())}", f"Hits: {hits or 'none'}"], not hits)


def check_never_picks():
    lines, passed = [], True
    for profile_id in ("unemployment_clock", "everify_choice"):
        plan = card(profile_id)
        lines.append(f"{profile_id}: verdict {plan['verdict']}, picked {plan['picked']}")
        passed &= plan["picked"] is None
    profile = PROFILES["early_start_date"]
    status, results = run(profile)
    for result in results:  # mark the later start safe by hand, so two options comply
        if result["scenario"] == "negotiate_later_start":
            result["key_figures"]["timing"] = dict(result["key_figures"]["timing"], result="safe")
    plan = build_plan(status, results, profile, RULES)
    lines.append(f"Arjun, later start marked safe: verdict {plan['verdict']}, picked {plan['picked']}, "
                 f"listed {[item['text'] for item in plan['alternatives']]}")
    passed &= plan["verdict"] == "several" and plan["picked"] is None and len(plan["alternatives"]) == 2
    report("C: never picks when two or more comply", lines, passed)


def check_closing_and_sources():
    cards = variant_cards()
    unsourced = [(name, item["text"][:60]) for name, plan in cards.items() for item in plan["steps"]
                 if not item["rule_paths"] and not item["other_source"]]
    wrong_end = [name for name, plan in cards.items()
                 if plan["closing"] != (CLOSING_NO_OPTION if plan["verdict"] in NO_OPTION_VERDICTS
                                        else CLOSING_DEPENDS if plan["verdict"] == "depends" else CLOSING)]
    lines = [f"Closing line: {CLOSING}", f"Cards without it: {wrong_end or 'none'}",
             f"Steps without a source: {unsourced or 'none'}"]
    report("D: DSO closing line; every step has a source", lines, not unsourced and not wrong_end)


def check_edge_states():
    profile = PROFILES["early_start_date"]
    status, results = run(profile)
    none_plan = build_plan(status, [r for r in results if r["scenario"] not in ("premium_plus_short_delay",
                                                                            "negotiate_later_start")], profile, RULES)
    unhandled = dict(status, unhandled_case=True, message="The grace period after OPT ended on 2026-11-01.")
    unhandled_plan = build_plan(unhandled, results, profile, RULES)
    daniel = PROFILES["everify_choice"]
    d_status, d_results = run(daniel)
    only_missing = build_plan(d_status, [r for r in d_results if r["scenario"] == "switch_employers_later"],
                              daniel, RULES)
    nothing = build_plan(status, [], profile, RULES)
    over = copy.deepcopy(PROFILES["unemployment_clock"])
    over["unemployment_days_used"] = 95  # already over the limit: every option is "can't be checked"
    o_status, o_results = run(over)
    over_plan = build_plan(o_status, o_results, over, RULES)
    over_alone = build_plan(o_status, [], over, RULES)  # a violation and no comparisons: not "nothing to decide"
    lines = [f"all rejected: {none_plan['verdict']} | {none_plan['answer']}",
             f"unhandled: {unhandled_plan['verdict']} | {unhandled_plan['answer']}",
             f"only missing data: {only_missing['verdict']} | {only_missing['answer']}",
             f"no comparisons: {nothing['verdict']} | {nothing['answer']}",
             f"already over the limit: {over_plan['verdict']} | {over_plan['answer']}",
             f"over the limit, no comparisons: {over_alone['verdict']}, {len(over_alone['steps'])} steps"]
    passed = (none_plan["verdict"] == "none" and none_plan["picked"] is None and len(none_plan["why_not"]) == 2
              and none_plan["answer"] == "None of the options we model keeps you within the rules. "
                                         "Speak with your DSO now."
              and unhandled_plan["verdict"] == "cannot_work_out" and not unhandled_plan["steps"]
              and only_missing["verdict"] == "cannot_work_out" and only_missing["picked"] is None
              and nothing["verdict"] == "no_decision"
              and over_plan["verdict"] == "violation" and not over_plan["steps"]
              and over_plan["answer"] == "Your situation already breaks a rule: you have used 95 unemployment "
                                        "days, over the 90-day limit."
              and over_alone["verdict"] == "violation" and over_alone["closing"] == CLOSING_NO_OPTION)
    report("E: none, cannot_work_out and no_decision", lines, passed)


def check_refinements():
    arjun, sofia = card("early_start_date"), card("unemployment_clock")
    texts = [item["text"] for item in arjun["steps"]]
    caveats = [caveat for item in arjun["steps"] for caveat in item["caveats"]]
    lines = [f"Arjun step {number}: {item['text']} | caveats: {item['caveats']}"
             for number, item in enumerate(arjun["steps"], 1)]
    long_steps = [item["text"] for plan in variant_cards().values() for item in plan["steps"]
                  if ". " in item["text"].rstrip(".")]
    lines.append(f"Steps longer than one sentence: {long_steps or 'none'}")
    passed = (any("Your card starts on the later of your requested start (2027-01-05) and the approval date, so "
                  "between 2027-01-05 and 2027-01-14. Work can begin only once your EAD card has arrived"
                  in caveat for caveat in caveats)
              and any("2027-01-14 is when USCIS must act. If it asks for more evidence instead of approving, the "
                      "start date has to move again." in caveat for caveat in caveats)
              and any("$1780" in text for text in texts) and not long_steps
              and not any(re.search(r"\$\d{1,3},\d{3}", text) for plan in (arjun, sofia) for text in all_text(plan))
              and not any("EAD card has arrived" in text for text in all_text(sofia)))
    report("F: one-sentence steps; caveats; fee format", lines, passed)


def check_merge_and_fees():
    sofia, daniel = card("unemployment_clock"), card("everify_choice")
    alternatives = [item["text"] for item in daniel["alternatives"]]
    lines = [f"Sofia answer: {sofia['answer']}", f"Sofia steps: {[item['text'] for item in sofia['steps']]}",
             f"Daniel: {alternatives}"]
    passed = (sofia["answer"] == "To stay within the rules, start a qualifying job by 2026-12-21."
              and "option" not in sofia["answer"].lower() and sofia["picked"] is None
              and alternatives == ["Accept the E-Verify employer: an extra $470 filing for the STEM extension, "
                                   "36 authorized months",
                                   "Accept the non-E-Verify employer: no extra fees, 12 authorized months"])
    report("G: identical options merge; only the differing fee is shown", lines, passed)


def check_matrix_matches_card():
    profile = PROFILES["early_start_date"]
    status, results = run(profile)
    plan = build_plan(status, results, profile, RULES)
    lines, passed = [], True
    for result in results:
        check = assess(result, profile)
        line = next((item["text"] for item in plan["why_not"] if item["text"].startswith(result["title"] + ":")), None)
        depends = next((item["text"] for item in plan["depends"] if item["text"].startswith(result["title"] + " (")),
                       None)
        lines.append(f"{result['scenario']}: matrix '{check['short']}' | card {line or depends or '(complies)'}")
        if check["status"] == "rejected":
            passed &= line == f"{result['title']}: {check['reason']}"
        elif check["status"] == "depends":
            passed &= line is None and depends is not None and depends.endswith(f": {check['reason']}")
        else:
            passed &= line is None and result["scenario"] == plan["picked"]
    premium = assess(next(r for r in results if r["scenario"] == "pay_premium_processing"), profile)
    passed &= premium["status"] == "rejected" and premium["short"] == "Not within the rules: up to 2 days late"
    report("H: matrix outcome and card use the same check", lines, passed)


def check_new_demo_students():
    amara, tomas = card("over_unemployment_limit"), card("not_filed_yet")
    tomas_steps = [item["text"] for item in tomas["steps"]]
    lines = [f"Amara: {amara['verdict']} | {amara['answer']} | {amara['closing']} | steps {len(amara['steps'])}",
             f"Tomas: {tomas['verdict']}, picked {tomas['picked']} | {tomas['answer']}",
             f"Tomas steps: {tomas_steps}",
             f"Tomas why not: {[item['text'] for item in tomas['why_not']]}"]
    passed = (amara["verdict"] == "violation" and amara["closing"] == CLOSING_NO_OPTION and not amara["steps"]
              and amara["answer"] == ("Your situation already breaks a rule: you have used 97 unemployment "
                                      "days, over the 90-day limit.")
              and tomas["verdict"] == "one" and tomas["picked"] == "file_now" and tomas["closing"] == CLOSING
              and "Unemployment days through 2027-06-14: 13 to 49 of 90, depending on the approval date." in tomas_steps
              and len(tomas["why_not"]) == 1)
    report("I: added students (Amara red card, Tomas files now)", lines, passed)


def check_approval_timing():
    arjun, daniel, tomas = card("early_start_date"), card("everify_choice"), card("not_filed_yet")
    depends = arjun["depends"][0]
    why = {item["text"].split(":")[0]: item["text"] for item in arjun["why_not"]}
    profile = PROFILES["early_start_date"]
    status, results = run(profile)
    only_window = build_plan(status, [r for r in results if r["scenario"] != "premium_plus_short_delay"], profile, RULES)
    lines = [f"Arjun depends: {depends['text']} | {depends['caveats']}",
             f"Arjun why not: {list(why.values())}",
             f"No safe option: {only_window['verdict']} | {only_window['answer']} | {only_window['closing']}",
             f"Daniel (approved): {daniel['answer']}"]
    passed = (depends["text"] == "Negotiate a later start date (2027-05-10, no extra fees): within the rules only "
                                 "if USCIS approves between 2027-02-09 and 2027-05-10."
              and depends["caveats"] == ["An earlier approval starts the card sooner, and more than 90 unemployment "
                                         "days pass before 2027-05-10 (up to 125).",
                                         "If approval comes after 2027-05-10, the job start would have to move "
                                         "again; 80% of cases are completed by that ESTIMATE."]
              and why["Pay for premium processing"].endswith("It works only if USCIS acts by 2027-01-12, before "
                                                             "its deadline.")
              and why["Wait (no action)"] == ("Wait (no action): approval can come as late as the normal processing "
                                              "ESTIMATE (2027-05-10), 118 calendar days after the 2027-01-12 job "
                                              "start it keeps, and work can't begin before approval.")
              and "unemployment" not in why["Wait (no action)"]
              and arjun["answer"] == ("One option keeps you within the rules whatever the approval date: Premium "
                                      "processing + short delay.")
              and tomas["answer"].startswith("One option keeps you within the rules whatever the approval date:")
              and "whatever" not in daniel["answer"]
              and only_window["verdict"] == "depends" and only_window["picked"] is None
              and only_window["closing"] == CLOSING_DEPENDS and len(only_window["depends"]) == 1)
    report("J: approval timing (depends, why not, no safe option, headline)", lines, passed)


if __name__ == "__main__":
    check_verdicts()
    check_advice_words()
    check_never_picks()
    check_closing_and_sources()
    check_edge_states()
    check_refinements()
    check_merge_and_fees()
    check_matrix_matches_card()
    check_new_demo_students()
    check_approval_timing()
    print(f"{sum(RESULTS)} of {len(RESULTS)} checks passed")
