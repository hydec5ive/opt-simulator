"""
OPT Timeline Simulator: a profile from the student's own answers.

What this file does
-------------------
1. build_profile(answers): turns form answers into a profile with the same
   keys as profiles.json, so engine.py and comparator.py run on it unchanged.
2. pick_scenarios(profile): chooses which scenarios to compare, from the
   application status and employment status (SCENARIOS_BY_SITUATION below).
   Whether a picked scenario can actually run is left to the comparator, which
   reports "can't be evaluated" with the missing data.
3. what_if_unknowns(profile, ...): for every "not sure" answer (STEM degree,
   an employer's E-Verify status), runs the engine and comparator once with
   "yes" and once with "no", and reports what changes.

Ground rules this file follows
------------------------------
- No OPT rule, fee, or duration is computed here. Every number comes from the
  engine or the comparator, which read rules.json.
- The scenario table is a PRODUCT decision (which comparisons to offer), not a
  government rule, so it lives here and not in rules.json.
- No Streamlit: everything here can be tested from the command line.
"""

import copy

from comparator import compare_scenarios, months_for_path
from engine import RuleBook, get_status

CUSTOM_PROFILE_ID = "custom"

APPLICATION_STATUSES = ("not_filed", "pending", "approved")
EMPLOYMENT_STATUSES = ("offer_accepted", "employed", "unemployed", "deciding", "self_employed")

# The scenario sets the three demo profiles use.
PENDING_OFFER_SCENARIOS = ["pay_premium_processing", "negotiate_later_start", "wait_and_risk_offer",
                           "premium_plus_short_delay"]
# Premium processing already requested: no fee to decide on, and USCIS must act by the guarantee date,
# so the options built on the normal processing estimate don't apply.
PREMIUM_PAID_SCENARIOS = ["keep_offer_date_premium_paid", "move_start_to_guarantee"]
UNEMPLOYED_SCENARIOS = ["find_job_within_20_days", "find_job_after_limit", "take_any_qualifying_employment"]
COMPETING_OFFER_SCENARIOS = ["accept_everify_employer", "accept_non_everify_employer", "switch_employers_later"]
FILING_DATE_SCENARIOS = ["file_now", "file_at_window_close"]

# (application_status, employment_status) -> scenarios to compare.
# A combination that isn't listed gets no comparison; the status section still applies.
SCENARIOS_BY_SITUATION = {
    **{("not_filed", employment): FILING_DATE_SCENARIOS
       for employment in ("offer_accepted", "employed", "unemployed", "deciding")},
    ("pending", "offer_accepted"): PENDING_OFFER_SCENARIOS,
    ("pending", "deciding"): COMPETING_OFFER_SCENARIOS,
    ("approved", "unemployed"): UNEMPLOYED_SCENARIOS,
    ("approved", "deciding"): COMPETING_OFFER_SCENARIOS,
}

# Name used for an employer the student hasn't found yet, in what-if runs only.
FUTURE_EMPLOYER = "a future employer"


def pick_scenarios(profile):
    """Return the scenario names to compare for this profile's situation (may be empty)."""
    situation = (profile.get("application_status"), profile.get("employment_status"))
    scenarios = SCENARIOS_BY_SITUATION.get(situation, [])
    if scenarios is PENDING_OFFER_SCENARIOS and profile.get("premium_processing_paid"):
        return list(PREMIUM_PAID_SCENARIOS)
    # Already on the STEM extension: the competing-offer scenarios are about getting the extension.
    if profile.get("opt_type") == "stem_extension" and scenarios is COMPETING_OFFER_SCENARIOS:
        return []
    return list(scenarios)


def iso(value):
    """A date (or None, or an ISO string) as an ISO string or None."""
    if value is None or isinstance(value, str):
        return value or None
    return value.isoformat()


def build_profile(answers, check_date):
    """Turn form answers into a profile shaped like the ones in profiles.json.

    Only fields that apply to the chosen statuses are kept, so a "not filed"
    student never carries approval dates, and so on.
    """
    status = answers["application_status"]
    employment = answers["employment_status"]
    filed = status in ("pending", "approved")
    profile = {
        "id": CUSTOM_PROFILE_ID,
        "name": answers.get("name") or "You",
        "degree_level": answers["degree_level"],
        "major": answers["major"],
        "stem_designated": answers.get("stem_designated"),  # True, False, or None ("not sure")
        "program_end_date": iso(answers["program_end_date"]),
        "opt_type": answers["opt_type"],
        "application_status": status,
        "application_filed_date": iso(answers.get("application_filed_date")) if filed else None,
        "filed_online": answers.get("filed_online"),  # for not_filed: how they plan to file
        "dso_recommendation_date": iso(answers.get("dso_recommendation_date")),
        "service_center": answers.get("service_center") if status in ("not_filed", "pending") else None,
        "premium_processing_paid": bool(answers.get("premium_processing_paid")) if status == "pending" else False,
        "opt_requested_start_date": (iso(answers.get("opt_requested_start_date"))
                                     if status in ("not_filed", "pending") else None),
        "opt_approved_start_date": iso(answers.get("opt_approved_start_date")) if status == "approved" else None,
        "opt_approved_end_date": iso(answers.get("opt_approved_end_date")) if status == "approved" else None,
        "employment_status": employment,
        "current_employer": None,
        "employer_everify": None,
        "unemployment_days_used": answers.get("unemployment_days_used") or 0,
        "unemployment_days_as_of": iso(answers.get("unemployment_days_as_of")) or iso(check_date),
        "special_situations": list(answers.get("special_situations") or []),
    }
    if profile["premium_processing_paid"]:
        profile["premium_requested_date"] = iso(answers.get("premium_requested_date"))
    if employment in ("offer_accepted", "employed"):
        profile["current_employer"] = answers.get("current_employer") or "Your employer"
        profile["employer_everify"] = answers.get("employer_everify")  # True, False, or None
        profile["offer_start_date"] = iso(answers.get("offer_start_date"))
    if employment == "unemployed" and status == "approved":
        profile["last_employment_end_date"] = iso(answers.get("last_employment_end_date"))
    if employment == "deciding":
        profile["competing_offers"] = [
            {"employer": offer["employer"], "everify": offer.get("everify"), "start_date": iso(offer.get("start_date"))}
            for offer in answers.get("competing_offers", []) if offer.get("employer")
        ]
    profile["scenarios_to_test"] = pick_scenarios(profile)
    return profile


def check_answers(answers, check_date=None):
    """List what's missing or inconsistent in the form answers (empty list = ready).

    Only completeness and shape: whether a date breaks an OPT rule is the
    engine's job, and it reports that itself.
    """
    problems = []
    for key, label in (("major", "Major"), ("program_end_date", "Program end date")):
        if not answers.get(key):
            problems.append(f"{label} is required.")
    status = answers.get("application_status")
    if status in ("pending", "approved") and not answers.get("application_filed_date"):
        problems.append("Date filed is required for a filed application.")
    if status == "approved":
        start, end = answers.get("opt_approved_start_date"), answers.get("opt_approved_end_date")
        if not (start and end):
            problems.append("Both card dates (start and end) are required for an approved application.")
        elif end <= start:
            problems.append("The card end date has to be after the card start date.")
    if status == "pending" and answers.get("premium_processing_paid"):
        requested, filed = answers.get("premium_requested_date"), answers.get("application_filed_date")
        if not requested:
            problems.append("Date you requested premium processing is required when it's already paid.")
        elif filed and requested < filed:
            problems.append("The premium processing request date can't be before the date filed.")
        elif check_date and requested > check_date:
            problems.append(f"The premium processing request date can't be after {check_date}, the date "
                            f"this tool calculates for.")
    if answers.get("employment_status") == "offer_accepted" and not answers.get("offer_start_date"):
        problems.append("Job start date is required when you've accepted an offer.")
    if answers.get("employment_status") == "deciding":
        named = [offer for offer in answers.get("competing_offers", []) if offer.get("employer")]
        if not named:
            problems.append("Enter at least one offer (employer name) when choosing between offers.")
    return problems


# ---------------------------------------------------------------------------
# "Not sure" answers: what changes under each answer
# ---------------------------------------------------------------------------

def unknown_answers(profile):
    """List the 'not sure' answers in a profile, each as (key, question, setter for a copy)."""
    unknowns = []
    if profile.get("opt_type") == "stem_extension":
        return unknowns  # STEM degree and E-Verify only matter for getting the extension
    if profile.get("stem_designated") is None:
        unknowns.append(("stem_designated", "Is the degree STEM-designated?",
                         lambda copy_, value: copy_.__setitem__("stem_designated", value)))
    if profile.get("current_employer") and profile.get("employer_everify") is None:
        employer = profile["current_employer"]
        employer = "your employer" if employer == "Your employer" else employer  # the blank-name default
        unknowns.append(("employer_everify", f"Is {employer} enrolled in E-Verify?",
                         lambda copy_, value: copy_.__setitem__("employer_everify", value)))
    for index, offer in enumerate(profile.get("competing_offers", [])):
        if offer.get("everify") is None:
            unknowns.append((f"competing_offers[{index}].everify", f"Is {offer['employer']} enrolled in E-Verify?",
                             lambda copy_, value, i=index: copy_["competing_offers"][i].__setitem__("everify", value)))
    # No employer at all yet: the future employer's E-Verify status is unknown by definition.
    if (not profile.get("current_employer") and not profile.get("competing_offers")
            and profile.get("stem_designated") is not False):
        def set_future_employer(copy_, value):
            copy_["current_employer"] = FUTURE_EMPLOYER
            copy_["employer_everify"] = value
        unknowns.append(("future_employer_everify", "Will your future employer be enrolled in E-Verify?",
                         set_future_employer))
    return unknowns


def months_text(profile, eligibility, rule_book):
    """Total authorized months under a STEM eligibility answer, from comparator.months_for_path."""
    if eligibility is True:
        return months_for_path(profile, rule_book, True)
    without, without_text = months_for_path(profile, rule_book, False)
    if eligibility is False:
        return without, without_text
    with_stem, with_text = months_for_path(profile, rule_book, True)
    return f"{without} or {with_stem}", f"{without_text}; or {with_text} ({eligibility})"


def answer_changes_nothing(comparison):
    """True when every side of a "not sure" comparison shows the same months, STEM answer and outcomes."""
    def view(side):
        return (side["total_authorized_months"], side["months_explanation"], side["stem_eligible"],
                [(result["title"], result["summary"]) for result in side["scenarios"]])
    sides = comparison["sides"]
    return len(sides) > 1 and all(view(side) == view(sides[0]) for side in sides)


def what_if_unknowns(profile, check_date, rules, processing_times):
    """For each 'not sure' answer, run the engine and comparator with yes and with no; report each side."""
    rule_book = RuleBook(rules)
    comparisons = []
    for key, question, set_value in unknown_answers(profile):
        sides = []
        for value, label in ((True, "Yes"), (False, "No")):
            variant = copy.deepcopy(profile)
            set_value(variant, value)
            status = get_status(variant, check_date, rules, processing_times)
            if status["unhandled_case"]:
                continue
            eligibility = status["stem_extension"]["eligible"]
            months, explanation = months_text(variant, eligibility, rule_book)
            results = compare_scenarios(variant, profile.get("scenarios_to_test", []), check_date, rules,
                                        processing_times)["scenarios"]
            sides.append({
                "answer": label,
                "stem_eligible": eligibility,
                "stem_reasons": status["stem_extension"]["reasons"],
                "total_authorized_months": months,
                "months_explanation": explanation,
                "scenarios": [result for result in results if result["evaluable"]],
            })
        if sides:
            comparisons.append({"key": key, "question": question, "sides": sides})
    return comparisons
