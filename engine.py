"""
OPT Timeline Simulator: status engine.

What this file does
-------------------
Give it one student profile (from profiles.json) and a date. It returns that
student's OPT status on that date: expiry date, unemployment days, STEM
extension eligibility, filing windows, and a list of risks.

Ground rules this file follows
------------------------------
1. Every rule value (durations, day limits, fees, thresholds) comes from
   rules.json. None is typed into this file. Change rules.json and the
   results change.
2. Each calculation has a comment naming the rules.json field it uses,
   written like  [rules.json: initial_opt.unemployment_days_limit]
3. DAY TYPES: day counts are CALENDAR days, except for the premium processing
   guarantee, which is in BUSINESS days (not weekends, not the federal
   holidays in rules.json). Every function that counts days says which kind
   in its docstring, and every BUSINESS-day value has "business" in its name.
4. If a profile hits a situation listed in rules.json -> rules_not_modeled,
   the engine stops and returns the unhandled_case disclaimer. It doesn't
   guess.

Only the Python standard library is used (no extra packages).
"""

import calendar
import json
from datetime import date, timedelta
from pathlib import Path

# Folder this file lives in, so rules.json / profiles.json are found
# no matter where the script is run from.
PROJECT_FOLDER = Path(__file__).resolve().parent

# DATE CONVENTION, not an immigration rule: an authorization period that
# starts on 2026-06-15 and lasts N months ends the day BEFORE the same date N
# months later (e.g. 2027-06-14). That matches the approved card dates already
# in profiles.json. This value is the "day before" step, in CALENDAR days.
INCLUSIVE_END_DATE_ADJUSTMENT_DAYS = 1

# Calendar fact used only for month arithmetic, not an OPT rule. Taken from
# Python's calendar module so no number is typed here.
MONTHS_IN_A_YEAR = len(calendar.month_name) - 1


# ---------------------------------------------------------------------------
# Loading files
# ---------------------------------------------------------------------------

def load_rules(path=PROJECT_FOLDER / "rules.json"):
    """Read rules.json and return it as a Python dictionary."""
    with open(path, encoding="utf-8") as rules_file:
        return json.load(rules_file)


def load_profiles(path=PROJECT_FOLDER / "profiles.json"):
    """Read profiles.json and return the list of student profiles."""
    with open(path, encoding="utf-8") as profiles_file:
        return json.load(profiles_file)["profiles"]


def load_demo_check_date(path=PROJECT_FOLDER / "profiles.json"):
    """Return the default check date from profiles.json (demo_check_date), so results are reproducible."""
    with open(path, encoding="utf-8") as profiles_file:
        return date.fromisoformat(json.load(profiles_file)["demo_check_date"])


def load_processing_times(path=PROJECT_FOLDER / "processing_times.json"):
    """Read the hand-entered processing_times.json, or return None if it doesn't exist."""
    # Offline only: this reads a local file. It never contacts USCIS.
    if not Path(path).exists():
        return None
    with open(path, encoding="utf-8") as processing_file:
        return json.load(processing_file)


class RuleBook:
    """Reads rule values from rules.json and remembers which ones were used."""

    def __init__(self, rules):
        """Wrap the rules dictionary and start an empty list of rules used."""
        self.rules = rules
        self.rules_used = {}  # rule path -> verification status

    def get(self, rule_path):
        """Return the value at a dotted path like 'initial_opt.duration_months'."""
        entry = self.rules
        for key in rule_path.split("."):
            entry = entry[key]
        # Most rules are {"value": ..., "verification_status": ...}.
        # Warning thresholds and disclaimers are plain values (our product
        # choices, not government rules), so they get their own label.
        if isinstance(entry, dict) and "value" in entry:
            self.rules_used[rule_path] = entry.get("verification_status", "UNKNOWN")
            return entry["value"]
        self.rules_used[rule_path] = "PRODUCT_DECISION (not a government rule)"
        return entry

    def unverified_rules_used(self):
        """List every government rule used so far that no human has verified yet."""
        return sorted(
            f"{rule_path} ({status})"
            for rule_path, status in self.rules_used.items()
            if status not in ("VERIFIED",) and not status.startswith("PRODUCT_DECISION")
        )


# ---------------------------------------------------------------------------
# Date helpers (all CALENDAR days)
# ---------------------------------------------------------------------------

def parse_date(text):
    """Turn an ISO date string like '2026-12-18' into a date, or None if blank."""
    return date.fromisoformat(text) if text else None


def add_months(start_date, months):
    """Return the same day-of-month a number of months later (clamped to month end)."""
    month_index = start_date.month - 1 + months
    year = start_date.year + month_index // MONTHS_IN_A_YEAR
    month = month_index % MONTHS_IN_A_YEAR + 1
    last_day_of_month = calendar.monthrange(year, month)[1]
    return date(year, month, min(start_date.day, last_day_of_month))


def add_fractional_months(start_date, months):
    """Add a month count that may have a fraction (like 3.5), returning a CALENDAR date."""
    # Whole months use add_months. A leftover fraction (e.g. the .5 in 3.5) is
    # turned into CALENDAR days using the length of the month that follows,
    # rounded to the nearest whole day.
    whole_months = int(months)
    fraction_of_month = months - whole_months
    after_whole_months = add_months(start_date, whole_months)
    days_in_that_month = calendar.monthrange(after_whole_months.year, after_whole_months.month)[1]
    return after_whole_months + timedelta(days=round(fraction_of_month * days_in_that_month))


def end_of_period(start_date, months):
    """Return the last authorized day of a period of N months (CALENDAR dates)."""
    return add_months(start_date, months) - timedelta(days=INCLUSIVE_END_DATE_ADJUSTMENT_DAYS)


def calendar_days_between(earlier_date, later_date):
    """Count CALENDAR days from earlier_date to later_date (negative if reversed)."""
    return (later_date - earlier_date).days


def get_federal_holidays(rule_book):
    """Return the federal holiday dates and the years they cover, from rules.json."""
    # [rules.json: federal_holidays]  (observed dates, from OPM)
    holiday_entries = rule_book.get("federal_holidays")
    holiday_dates = {parse_date(entry["date"]) for entry in holiday_entries}
    # [rules.json: federal_holidays.years_covered]
    years_covered = set(rule_book.rules["federal_holidays"]["years_covered"])
    return holiday_dates, years_covered


def add_business_days(start_date, business_days, rule_book):
    """Return the date N BUSINESS days after start_date, skipping weekends and federal holidays."""
    # BUSINESS days: not Saturday, not Sunday, not a date in rules.json -> federal_holidays.
    # The count starts the day AFTER start_date.
    holiday_dates, years_covered = get_federal_holidays(rule_book)
    weekend_days = (calendar.SATURDAY, calendar.SUNDAY)
    current_date = start_date
    business_days_counted = 0
    holidays_skipped = []
    years_not_covered = set()
    while business_days_counted < business_days:
        current_date += timedelta(days=1)
        if current_date.year not in years_covered:
            years_not_covered.add(current_date.year)
        if current_date.weekday() in weekend_days:
            continue
        if current_date in holiday_dates:
            holidays_skipped.append(current_date)
            continue
        business_days_counted += 1
    return {
        "result_date": current_date,
        "holidays_skipped": holidays_skipped,
        # If the count ran into a year with no holiday list, the real date may be later.
        "years_without_holiday_list": sorted(years_not_covered),
    }


def describe_window(on_date, opens_on, closes_on):
    """Say whether a filing window is not open yet, open, or closed (CALENDAR days)."""
    if on_date < opens_on:
        days_until_open = calendar_days_between(on_date, opens_on)
        return {
            "state": "not open yet",
            "opens_on": opens_on,
            "closes_on": closes_on,
            "calendar_days_until_open": days_until_open,
            "calendar_days_left": calendar_days_between(on_date, closes_on) if closes_on else None,
            "summary": f"Not open yet. Opens {opens_on} ({days_until_open} calendar days from now)"
                       + (f" and closes {closes_on}." if closes_on else "."),
        }
    if closes_on is None:
        return {
            "state": "open",
            "opens_on": opens_on,
            "closes_on": None,
            "summary": f"Open since {opens_on}. Closing date is not defined in rules.json.",
        }
    if on_date <= closes_on:
        days_left = calendar_days_between(on_date, closes_on)
        return {
            "state": "open",
            "opens_on": opens_on,
            "closes_on": closes_on,
            "calendar_days_left": days_left,
            "summary": f"Open. Closes {closes_on} ({days_left} calendar days left).",
        }
    return {
        "state": "closed",
        "opens_on": opens_on,
        "closes_on": closes_on,
        "summary": f"Closed on {closes_on}.",
    }


# ---------------------------------------------------------------------------
# Unhandled cases
# ---------------------------------------------------------------------------

# How we spot each item in rules.json -> rules_not_modeled.items.
# The KEYS must match the item text in rules.json exactly.
# A profile can also list any item by name in "special_situations".
UNMODELED_CASE_DETECTORS = {
    "H-1B cap-gap extension":
        lambda profile: bool(profile.get("h1b_petition_filed")),
    "Travel while an application is pending":
        lambda profile: profile.get("application_status") == "pending"
        and bool(profile.get("travel_planned_while_pending")),
    "Change of status to another visa category":
        lambda profile: bool(profile.get("change_of_status_pending")),
    "Pre-completion OPT":
        lambda profile: profile.get("opt_type") == "pre_completion",
    "Self-employment and volunteer work edge cases":
        lambda profile: profile.get("employment_status") in ("self_employed", "volunteer"),
    "SEVIS transfers between schools":
        lambda profile: bool(profile.get("sevis_transfer_pending")),
    "Second OPT at a higher education level":
        lambda profile: bool(profile.get("previous_opt_at_lower_level")),
}

# Values the engine knows how to handle. Anything else goes to the DSO.
SUPPORTED_OPT_TYPES = ("initial", "stem_extension")
SUPPORTED_APPLICATION_STATUSES = ("not_filed", "pending", "approved")


def find_unmodeled_cases(profile, rule_book):
    """Return the rules_not_modeled items this profile matches, plus any items we can't detect."""
    # [rules.json: rules_not_modeled.items]
    unmodeled_items = rule_book.get("rules_not_modeled")["items"]
    listed_by_profile = set(profile.get("special_situations", []))

    matched_items = []
    items_without_detector = []
    for item in unmodeled_items:
        detector = UNMODELED_CASE_DETECTORS.get(item)
        if item in listed_by_profile or (detector and detector(profile)):
            matched_items.append(item)
        elif detector is None:
            items_without_detector.append(item)

    # Profile values the engine wasn't built for also count as "not modeled".
    if profile.get("opt_type") not in SUPPORTED_OPT_TYPES and "Pre-completion OPT" not in matched_items:
        matched_items.append(f"Unsupported opt_type: {profile.get('opt_type')!r}")
    if profile.get("application_status") not in SUPPORTED_APPLICATION_STATUSES:
        matched_items.append(f"Unsupported application_status: {profile.get('application_status')!r}")
    if profile.get("opt_type") == "stem_extension" and profile.get("application_status") == "not_filed":
        # The STEM filing window is relative to the initial OPT end date, which the engine
        # reports for a student on initial OPT. A not-yet-filed extension isn't modeled here.
        matched_items.append("STEM extension not filed yet: enter the initial OPT details instead; "
                             "the STEM extension filing window is shown there")

    return matched_items, items_without_detector


# ---------------------------------------------------------------------------
# The five status pieces
# ---------------------------------------------------------------------------

def get_opt_dates(profile, on_date, rule_book):
    """Work out OPT start, expiry (or expected expiry), grace period, and phase (CALENDAR days)."""
    application_status = profile["application_status"]
    notes = []

    if profile["opt_type"] == "stem_extension":
        # [rules.json: stem_extension.duration_months]
        period_months = rule_book.get("stem_extension.duration_months")
    else:
        # [rules.json: initial_opt.duration_months]
        period_months = rule_book.get("initial_opt.duration_months")

    if application_status == "approved":
        start_date = parse_date(profile["opt_approved_start_date"])
        expiry_date = parse_date(profile["opt_approved_end_date"])
        expiry_is_expected = False
        # Cross-check the card dates against the duration in rules.json.
        rule_based_expiry = end_of_period(start_date, period_months)
        if rule_based_expiry != expiry_date:
            notes.append(
                f"Card end date {expiry_date} differs from start + {period_months} months "
                f"({rule_based_expiry}). The card date is used."
            )
    else:  # pending or not_filed: dates follow the requested (or planned) start date
        start_date = parse_date(profile.get("opt_requested_start_date"))
        expiry_date = end_of_period(start_date, period_months) if start_date else None
        expiry_is_expected = True
        if start_date is None:
            word = "planned" if application_status == "not_filed" else "requested"
            notes.append(f"No {word} OPT start date entered, so the expected OPT start and end dates "
                         f"can't be worked out.")
        else:
            # USCIS Policy Manual, Vol 2, Part F, Ch 5: the card starts on the later of the two.
            notes.append(
                "The card starts on the later of the requested start date and the approval date, so these "
                "dates move later if approval comes after the requested start. Confirm with your DSO."
            )

    # [rules.json: initial_opt.grace_period_days_after_opt_ends]  (CALENDAR days)
    grace_period_days = rule_book.get("initial_opt.grace_period_days_after_opt_ends")
    grace_period_end_date = expiry_date + timedelta(days=grace_period_days) if expiry_date else None

    if application_status == "not_filed":
        phase = "not filed yet"
    elif application_status == "pending":
        phase = "application pending"
    elif on_date < start_date:
        phase = "approved, not started yet"
    elif on_date <= expiry_date:
        phase = "active"
    elif on_date <= grace_period_end_date:
        phase = "grace period after OPT ended"
    else:
        phase = "OPT and grace period ended"

    return {
        "phase": phase,
        "start_date": start_date,
        "expiry_date": expiry_date,
        "expiry_is_expected": expiry_is_expected,
        "calendar_days_until_expiry": calendar_days_between(on_date, expiry_date) if expiry_date else None,
        "grace_period_end_date": grace_period_end_date,
        "notes": notes,
    }


def get_normal_processing_estimate(profile, processing_times):
    """Estimate a normal (non-premium) approval date from processing_times.json, or explain why not."""
    # Source: processing_times.json (entered by hand). Never guessed.
    estimate = new_estimate(applies=profile["application_status"] == "pending")
    if not estimate["applies"]:
        estimate["message"] = ("Not needed: application not filed yet (see the filing plan)."
                               if profile["application_status"] == "not_filed"
                               else "Not needed: application is not pending.")
        return estimate
    return estimate_from_filing_date(estimate, parse_date(profile.get("application_filed_date")),
                                     profile.get("service_center"), processing_times)


def new_estimate(applies):
    """An empty processing estimate, filled in by estimate_from_filing_date."""
    return {
        "applies": applies,
        "available": False,
        "label": "ESTIMATE",
        "estimated_approval_date": None,
        "months_estimate": None,
        "looked_up_date": None,
        "verification_status": None,
        "caveat": None,
        "message": "",
    }


def estimate_from_filing_date(estimate, filed_date, service_center, processing_times):
    """Fill in a normal processing estimate for an application filed (or to be filed) on filed_date."""
    if processing_times is None:
        estimate["message"] = "processing_times.json not found, so no normal processing estimate is shown."
        return estimate

    # [processing_times.json: _uscis_caveat, looked_up_date]
    estimate["caveat"] = processing_times.get("_uscis_caveat")
    estimate["looked_up_date"] = parse_date(processing_times.get("looked_up_date"))

    # [processing_times.json: service_centers.<center>]
    center_entry = processing_times.get("service_centers", {}).get(service_center)
    if center_entry is None:
        estimate["message"] = (f"No processing time entered for service center {service_center!r} in "
                               f"processing_times.json.")
        return estimate

    # [processing_times.json: service_centers.<center>.months_estimate]
    months_estimate = center_entry.get("months_estimate")
    estimate["verification_status"] = center_entry.get("verification_status")
    if months_estimate is None:
        estimate["message"] = (f"Normal processing time for {service_center} has not been entered yet "
                               f"(processing_times.json -> months_estimate is empty), so no approval date "
                               f"is estimated. See README_DATA.md to add it.")
        return estimate

    if filed_date is None:
        estimate["message"] = "No application_filed_date in the profile, so no estimate can be made."
        return estimate

    # Point estimate = filing date + months_estimate  (CALENDAR date arithmetic)
    # WORDING RULE: this is a percentile from USCIS, not a promise. Never say
    # "will be approved by". Say what share of cases finish within that time.
    estimated_approval_date = add_fractional_months(filed_date, months_estimate)
    looked_up_text = estimate["looked_up_date"] or "NOT RECORDED"

    # [processing_times.json: percentile_completed_within]
    percentile = processing_times.get("percentile_completed_within")
    if percentile is not None:
        share_of_cases = f"{percentile}% of cases like this are completed within {months_estimate} months"
    else:
        share_of_cases = f"USCIS's published processing time for cases like this is {months_estimate} months"

    estimate.update({
        "available": True,
        "months_estimate": months_estimate,
        "percentile": percentile,
        "estimated_approval_date": estimated_approval_date,
        "message": (f"ESTIMATE: {share_of_cases} (USCIS, {service_center}, looked up {looked_up_text}, "
                    f"{estimate['verification_status']}). For an application filed {filed_date}, that "
                    f"points to around {estimated_approval_date}. {estimate['caveat']}"),
    })
    return estimate


def get_unemployment(profile, on_date, opt_dates, rule_book):
    """Count unemployment days used and remaining. Unemployment days are CALENDAR days."""
    notes = []

    if profile["opt_type"] == "stem_extension":
        # [rules.json: stem_extension.total_unemployment_days_limit]
        # Cumulative across initial OPT plus the extension, not added on top.
        unemployment_days_limit = rule_book.get("stem_extension.total_unemployment_days_limit")
    else:
        # [rules.json: initial_opt.unemployment_days_limit]
        unemployment_days_limit = rule_book.get("initial_opt.unemployment_days_limit")

    unemployment_days_used_as_recorded = profile.get("unemployment_days_used", 0)
    unemployment_days_used = unemployment_days_used_as_recorded

    # The profile's count was taken on unemployment_days_as_of. For a student
    # who is unemployed while OPT is active, add the CALENDAR days from that
    # date to the date being checked.
    counted_as_of = parse_date(profile.get("unemployment_days_as_of"))
    clock_running = (
        opt_dates["phase"] == "active" and profile.get("employment_status") == "unemployed"
    )
    # [rules.json: initial_opt.unemployment_count_as_of_date_required]
    as_of_date_required = rule_book.get("initial_opt.unemployment_count_as_of_date_required")
    count_is_reliable = True

    if counted_as_of is None:
        count_is_reliable = not as_of_date_required
        notes.append(
            "Profile has no unemployment_days_as_of date, so the count can't be moved "
            "forward. It is shown as recorded."
        )
    elif clock_running and on_date > counted_as_of:
        unemployment_days_used += calendar_days_between(counted_as_of, on_date)
        notes.append(
            f"Projected: {unemployment_days_used_as_recorded} days recorded on {counted_as_of}, "
            f"plus {calendar_days_between(counted_as_of, on_date)} calendar days since then."
        )
    elif on_date < counted_as_of:
        notes.append(
            f"Date checked is before the count date ({counted_as_of}). The count is shown as "
            f"recorded and may be too high for this date."
        )

    unemployment_days_remaining = max(unemployment_days_limit - unemployment_days_used, 0)

    limit_reached_on = None
    if clock_running:
        # The day the last unemployment day runs out (CALENDAR days).
        limit_reached_on = on_date + timedelta(days=unemployment_days_remaining)
    elif opt_dates["phase"] in ("application pending", "approved, not started yet"):
        notes.append("The unemployment clock doesn't start until the OPT start date.")

    return {
        "day_type": "CALENDAR days",
        "unemployment_days_limit": unemployment_days_limit,
        "unemployment_days_used_as_recorded": unemployment_days_used_as_recorded,
        "unemployment_days_as_of": counted_as_of,
        "unemployment_days_used": unemployment_days_used,
        "unemployment_days_remaining": unemployment_days_remaining,
        "count_is_reliable": count_is_reliable,
        "clock_running": clock_running,
        "limit_reached_on_if_still_unemployed": limit_reached_on,
        "notes": notes,
    }


def check_employer_everify(employer_name, employer_everify, rule_book):
    """Say whether one employer meets the STEM E-Verify requirement."""
    # [rules.json: stem_extension.employer_must_be_everify]
    everify_required = rule_book.get("stem_extension.employer_must_be_everify")
    if not everify_required:
        return True, f"{employer_name}: E-Verify not required under current rules.json."
    if employer_everify is True:
        return True, f"{employer_name}: enrolled in E-Verify."
    if employer_everify is False:
        return False, f"{employer_name}: NOT enrolled in E-Verify, so no STEM extension through this employer."
    return None, f"{employer_name}: E-Verify status unknown."


def get_stem_eligibility(profile, rule_book):
    """Decide if the student can get the STEM extension, and explain why or why not."""
    reasons = []

    if profile["opt_type"] == "stem_extension":
        return {"eligible": "already on STEM extension", "reasons": ["Student is already on the STEM extension."]}

    if profile.get("stem_designated") is None:
        reasons.append(f"Not confirmed whether the degree ({profile.get('major')}) is STEM-designated. "
                       f"The DSO or the CIP code on the I-20 can confirm it.")
        return {"eligible": "depends on whether the degree is STEM-designated", "reasons": reasons}
    if not profile.get("stem_designated"):
        return {
            "eligible": False,
            "reasons": [f"Degree ({profile.get('major')}) is not marked STEM-designated."],
        }
    reasons.append(f"Degree ({profile.get('major')}) is marked STEM-designated.")

    # Check the current employer, or each competing offer if still deciding.
    employer_results = []
    if profile.get("current_employer"):
        employer_results.append(
            check_employer_everify(profile["current_employer"], profile.get("employer_everify"), rule_book)
        )
    for offer in profile.get("competing_offers", []):
        employer_results.append(check_employer_everify(offer["employer"], offer.get("everify"), rule_book))

    if not employer_results:
        eligible = "depends on employer"
        reasons.append("No employer yet. Eligibility depends on the future employer's E-Verify status.")
    else:
        reasons.extend(message for _, message in employer_results)
        outcomes = {passes for passes, _ in employer_results}
        if outcomes == {True}:
            eligible = True
        elif outcomes == {False}:
            eligible = False
        elif len(employer_results) == 1:
            eligible = "depends on the employer's E-Verify status"
        else:
            eligible = "depends on which offer is accepted"

    if profile["application_status"] == "pending":
        reasons.append("Initial OPT must be approved first (application is still pending).")

    # [rules.json: employment_rules.employment_must_relate_to_degree]
    if rule_book.get("employment_rules.employment_must_relate_to_degree"):
        reasons.append("Not checked by this tool: the job must relate to the degree.")
    # [rules.json: stem_extension.requires_training_plan_form]
    training_form = rule_book.get("stem_extension.requires_training_plan_form")
    reasons.append(f"Also required: training plan form {training_form} (not managed by this tool).")

    return {"eligible": eligible, "reasons": reasons}


def initial_filing_window(program_end_date, rule_book):
    """The initial OPT filing window: (opens_on, closes_on, days_before, days_after), CALENDAR days.
    Shared by the engine and the form's inline warnings, so both name the same dates."""
    # [rules.json: initial_opt.filing_window_days_before_program_end]  (CALENDAR days)
    days_before = rule_book.get("initial_opt.filing_window_days_before_program_end")
    # [rules.json: initial_opt.filing_window_days_after_program_end]  (CALENDAR days)
    days_after = rule_book.get("initial_opt.filing_window_days_after_program_end")
    return (program_end_date - timedelta(days=days_before), program_end_date + timedelta(days=days_after),
            days_before, days_after)


def requested_start_range(program_end_date, rule_book):
    """The allowed requested start dates for post-completion OPT, CALENDAR days.
    Returns (earliest, latest, latest_days, allowed_from, rule_in_words); shared with the form's warnings."""
    # [rules.json: initial_opt.requested_start_earliest_days_after_program_end]  (CALENDAR days)
    earliest_days = rule_book.get("initial_opt.requested_start_earliest_days_after_program_end")
    # [rules.json: initial_opt.requested_start_latest_days_after_program_end]  (CALENDAR days)
    latest_days = rule_book.get("initial_opt.requested_start_latest_days_after_program_end")
    allowed_from = {0: "on or after your program end date", 1: "after your program end date"}.get(
        earliest_days, f"at least {earliest_days} days after your program end date")
    latest = program_end_date + timedelta(days=latest_days)
    words = (f"Post-completion OPT must start {allowed_from} ({program_end_date}) and no later than "
             f"{latest_days} days after it ({latest}).")
    return program_end_date + timedelta(days=earliest_days), latest, latest_days, allowed_from, words


def get_filing_windows(profile, on_date, opt_dates, stem_eligibility, rule_book):
    """Report the initial OPT filing window and the STEM extension window (CALENDAR days)."""
    program_end_date = parse_date(profile["program_end_date"])
    opens_on, closes_on, _, _ = initial_filing_window(program_end_date, rule_book)
    initial_window = describe_window(on_date, opens_on=opens_on, closes_on=closes_on)

    # Was the application filed inside that window?
    filed_date = parse_date(profile.get("application_filed_date"))
    initial_window["filed_on"] = filed_date
    if filed_date:
        if filed_date < initial_window["opens_on"]:
            gap = calendar_days_between(filed_date, initial_window["opens_on"])
            initial_window["filed_inside_window"] = False
            initial_window["filing_note"] = f"Filed {filed_date}, {gap} calendar days BEFORE the window opened."
        elif filed_date > initial_window["closes_on"]:
            gap = calendar_days_between(initial_window["closes_on"], filed_date)
            initial_window["filed_inside_window"] = False
            initial_window["filing_note"] = f"Filed {filed_date}, {gap} calendar days AFTER the window closed."
        else:
            initial_window["filed_inside_window"] = True
            initial_window["filing_note"] = f"Filed {filed_date}, inside the window."

    # STEM extension window: only relevant if the student could get one.
    if opt_dates["expiry_date"] is None and profile["opt_type"] != "stem_extension" \
            and stem_eligibility["eligible"] is not False:
        stem_window = {"state": "not applicable", "summary": "Not worked out yet: it depends on the OPT "
                       "end date, which needs a requested OPT start date."}
    elif stem_eligibility["eligible"] is False or profile["opt_type"] == "stem_extension":
        stem_window = {"state": "not applicable", "summary": "Not applicable (not STEM-extension eligible)."}
        if profile["opt_type"] == "stem_extension":
            stem_window["summary"] = "Not applicable (already on STEM extension)."
    else:
        # [rules.json: stem_extension.filing_window_days_before_opt_expiry]  (CALENDAR days)
        stem_days_before = rule_book.get("stem_extension.filing_window_days_before_opt_expiry")

        # [rules.json: stem_extension.filing_deadline_rule]
        # "before_current_opt_expires": the last day to file is the current
        # OPT expiry date, the last day OPT is still in effect.
        stem_deadline_rule = rule_book.get("stem_extension.filing_deadline_rule")
        if stem_deadline_rule == "before_current_opt_expires":
            stem_closes_on = opt_dates["expiry_date"]
        else:
            stem_closes_on = None  # a rule value this engine doesn't recognize

        stem_window = describe_window(
            on_date,
            opens_on=opt_dates["expiry_date"] - timedelta(days=stem_days_before),
            closes_on=stem_closes_on,
        )
        if stem_closes_on is None:
            stem_window["summary"] += f" (Unrecognized filing_deadline_rule: {stem_deadline_rule!r}.)"
        if opt_dates["expiry_is_expected"]:
            stem_window["summary"] += " (Based on the EXPECTED OPT expiry.)"

    return {"initial_opt": initial_window, "stem_extension": stem_window}


def get_filing_plan(profile, on_date, filing_windows, processing_times, rule_book):
    """For a student who hasn't filed: the earliest and latest filing dates, each with an approval ESTIMATE."""
    # CALENDAR days throughout. Returns None when the application is already filed.
    if profile["application_status"] != "not_filed":
        return None
    window = filing_windows["initial_opt"]
    plan = {"available": False, "message": "", "earliest": None, "latest": None, "notes": []}
    if window["state"] == "closed":
        plan["message"] = f"The initial OPT filing window closed on {window['closes_on']}."
        return plan

    earliest, earliest_reason = (on_date, "the check date (window is open)") if window["state"] == "open" \
        else (window["opens_on"], "the day the filing window opens")
    latest, latest_reason = window["closes_on"], "the last day of the filing window"

    # [rules.json: initial_opt.days_after_dso_recommendation_to_file]  (CALENDAR days)
    dso_days = rule_book.get("initial_opt.days_after_dso_recommendation_to_file")
    dso_date = parse_date(profile.get("dso_recommendation_date"))
    if dso_date:
        dso_deadline = dso_date + timedelta(days=dso_days)
        if dso_date > earliest:
            earliest, earliest_reason = dso_date, "the DSO recommendation date"
        if dso_deadline < latest:
            latest, latest_reason = dso_deadline, f"{dso_days} calendar days after the DSO recommendation"
    else:
        plan["notes"].append(f"Filing also needs the DSO's OPT recommendation in SEVIS, and the I-765 must be "
                             f"filed within {dso_days} calendar days of it. No recommendation date was "
                             f"entered, so that limit isn't applied to these dates.")
    if latest < earliest:
        plan["message"] = (f"No filing date fits: the latest allowed date ({latest}, {latest_reason}) is "
                           f"before the earliest ({earliest}, {earliest_reason}).")
        return plan

    for key, filing_date, reason in (("earliest", earliest, earliest_reason), ("latest", latest, latest_reason)):
        estimate = estimate_from_filing_date(new_estimate(applies=True), filing_date,
                                             profile.get("service_center"), processing_times)
        plan[key] = {"filing_date": filing_date, "reason": reason, "estimate": estimate}
    plan["available"] = True
    plan["message"] = (f"Earliest filing date {earliest} ({earliest_reason}); latest {latest} "
                       f"({latest_reason}); {calendar_days_between(earliest, latest)} calendar days apart.")
    return plan


def get_risks(profile, on_date, opt_dates, unemployment, filing_windows, processing_estimate, rule_book):
    """List rule violations and risks, most serious first."""
    risks = []

    def add(level, message, kind="other", **facts):
        """Add one risk: a level (VIOLATION, URGENT, WARNING, INFO), its message, a kind tag, and its figures."""
        # kind and facts carry the same figures the message states, for the page's headline.
        risks.append({"level": level, "message": message, "kind": kind, "facts": facts})

    # --- Unemployment limit (CALENDAR days) ---
    # [rules.json: warning_thresholds.unemployment_days_remaining_urgent]
    urgent_threshold = rule_book.get("warning_thresholds.unemployment_days_remaining_urgent")
    # [rules.json: warning_thresholds.unemployment_days_remaining_warn]
    warn_threshold = rule_book.get("warning_thresholds.unemployment_days_remaining_warn")
    remaining = unemployment["unemployment_days_remaining"]

    if unemployment["unemployment_days_used"] > unemployment["unemployment_days_limit"]:
        add("VIOLATION", f"Unemployment days used ({unemployment['unemployment_days_used']}) exceed "
                         f"the limit ({unemployment['unemployment_days_limit']}).",
            kind="unemployment_over_limit", used=unemployment["unemployment_days_used"], limit=unemployment["unemployment_days_limit"])
    elif unemployment["clock_running"] and remaining <= urgent_threshold:
        add("URGENT", f"Only {remaining} unemployment days left. Limit reached on "
                      f"{unemployment['limit_reached_on_if_still_unemployed']} without qualifying employment.",
            kind="unemployment_low", remaining=remaining, limit_date=unemployment["limit_reached_on_if_still_unemployed"])
    elif unemployment["clock_running"] and remaining <= warn_threshold:
        add("WARNING", f"{remaining} unemployment days left. Limit reached on "
                       f"{unemployment['limit_reached_on_if_still_unemployed']} without qualifying employment.",
            kind="unemployment_low", remaining=remaining, limit_date=unemployment["limit_reached_on_if_still_unemployed"])

    if not unemployment["count_is_reliable"]:
        # [rules.json: initial_opt.unemployment_count_as_of_date_required]
        add("WARNING", "Profile is missing unemployment_days_as_of, which rules.json requires. "
                       "Unemployment numbers can't be projected and may be out of date.",
            kind="unemployment_count_unreliable")

    # --- Starting work before the card's start date ---
    # [rules.json: employment_rules.may_work_before_ead_approved]
    may_work_early = rule_book.get("employment_rules.may_work_before_ead_approved")
    offer_start_date = parse_date(profile.get("offer_start_date"))
    offer_blocked_by_card_start = bool(
        not may_work_early and offer_start_date and opt_dates["start_date"]
        and offer_start_date < opt_dates["start_date"]
    )
    if offer_blocked_by_card_start:
        gap = calendar_days_between(offer_start_date, opt_dates["start_date"])
        start_label = "requested" if opt_dates["expiry_is_expected"] else "approved"
        add("URGENT", f"Offer starts {offer_start_date}, {gap} calendar days before the {start_label} "
                      f"OPT start date {opt_dates['start_date']}. Work can't begin before the EAD is "
                      f"approved AND its start date is reached. PREMIUM PROCESSING CANNOT HELP: it "
                      f"only speeds up the decision, and work still can't start before the card's "
                      f"start date. Options are a later job start date or talking to your DSO.",
            kind="offer_before_card_start", offer_start_date=offer_start_date, gap=gap, opt_start=opt_dates["start_date"])

    # --- Pending application vs. offer start: the premium processing question ---
    if profile["application_status"] == "pending" and offer_start_date and not offer_blocked_by_card_start:
        add_premium_processing_risk(profile, on_date, offer_start_date, opt_dates,
                                    processing_estimate, rule_book, add)

    # --- Gap between OPT start and job start counts as unemployment ---
    # Based on [rules.json: initial_opt.unemployment_days_limit] note:
    # "Aggregate unemployment days allowed during post-completion OPT".
    job_starts = [(offer["employer"], parse_date(offer.get("start_date")), True)
                  for offer in profile.get("competing_offers", [])]
    if offer_start_date and profile.get("current_employer"):
        job_starts.append((profile["current_employer"], offer_start_date, False))
    for employer, job_start, is_competing_offer in job_starts:
        if job_start and opt_dates["start_date"] and job_start > opt_dates["start_date"]:
            gap = calendar_days_between(opt_dates["start_date"], job_start)
            prefix = f"If {employer} is accepted: starts" if is_competing_offer else f"{employer} starts"
            if opt_dates["expiry_is_expected"]:  # not approved yet: the card may start later than requested
                add("INFO", f"{prefix} {job_start}, up to {gap} calendar days after OPT can start "
                            f"({opt_dates['start_date']}). The card starts on the later of the requested start "
                            f"and the approval date, so a later approval means fewer of those days count as "
                            f"unemployment.", kind="job_start_gap")
            else:
                add("INFO", f"{prefix} {job_start}, {gap} calendar days after OPT starts "
                            f"({opt_dates['start_date']}). Those days would count as unemployment.",
                    kind="job_start_gap")

    # --- Requested OPT start outside the allowed range (post-completion OPT, not yet approved) ---
    requested_start = parse_date(profile.get("opt_requested_start_date"))
    if (profile.get("opt_type", "initial") == "initial" and requested_start
            and profile["application_status"] in ("pending", "not_filed")):
        program_end = parse_date(profile["program_end_date"])
        earliest, latest, latest_days, allowed_from, allowed = requested_start_range(program_end, rule_book)
        offset = calendar_days_between(program_end, requested_start)  # negative: before the program end
        relation = (f"{-offset} calendar days before your program end date" if offset < 0
                    else "your program end date" if offset == 0
                    else f"{offset} calendar days after your program end date")
        if requested_start < earliest or requested_start > latest:
            add("VIOLATION", f"Requested OPT start date {requested_start} is {relation}. {allowed}",
                kind="requested_start_out_of_range", too_early=requested_start < earliest,
                requested_start=requested_start, latest_days=latest_days, allowed_from=allowed_from)

    # --- Working before the OPT is approved ---
    # [rules.json: employment_rules.may_work_before_ead_approved]
    if (profile.get("employment_status") == "employed" and profile.get("opt_type", "initial") == "initial"
            and profile["application_status"] in ("pending", "not_filed") and not may_work_early):
        state = "still pending" if profile["application_status"] == "pending" else "not filed yet"
        conflict = (f" You chose 'Working now', but your job start date is in the future ({offer_start_date})."
                    if offer_start_date and offer_start_date > on_date else "")
        add("VIOLATION", f"You're working now, but your OPT application is {state}. Work can't begin before "
                         f"the EAD is approved and its start date is reached, so this is work without "
                         f"authorization.{conflict}",
            kind="working_before_approval", answers_conflict=bool(conflict))

    # --- Filing window problems ---
    initial_window = filing_windows["initial_opt"]
    if initial_window.get("filed_inside_window") is False:
        # [rules.json: initial_opt.filing_window_days_before_program_end, initial_opt.filing_window_days_after_program_end]
        days_before = rule_book.get("initial_opt.filing_window_days_before_program_end")
        days_after = rule_book.get("initial_opt.filing_window_days_after_program_end")
        add("VIOLATION", f"Initial OPT application was filed outside the filing window ({days_before} days "
                         f"before to {days_after} days after your program end date). "
                         f"{initial_window['filing_note']} Confirm the application status with your DSO.",
            kind="filed_outside_window", filing_note=initial_window["filing_note"],
            filed_early=initial_window["filed_on"] < initial_window["opens_on"])
    # [rules.json: warning_thresholds.filing_window_closing_warn_days]
    closing_warn_days = rule_book.get("warning_thresholds.filing_window_closing_warn_days")
    if (not initial_window.get("filed_on") and initial_window["state"] == "open"
            and initial_window["calendar_days_left"] <= closing_warn_days):
        add("URGENT", f"Initial OPT filing window closes in {initial_window['calendar_days_left']} calendar days.",
            kind="filing_window_closing", days_left=initial_window["calendar_days_left"], closes_on=initial_window["closes_on"])
    if not initial_window.get("filed_on") and initial_window["state"] == "closed":
        add("VIOLATION", "Initial OPT filing window has closed and no filing date is recorded.",
            kind="filing_window_closed", closes_on=initial_window["closes_on"])

    # --- STEM extension filing window closing ---
    # [rules.json: warning_thresholds.stem_filing_window_warn_days]  (CALENDAR days)
    stem_warn_days = rule_book.get("warning_thresholds.stem_filing_window_warn_days")
    stem_window = filing_windows["stem_extension"]
    if (stem_window["state"] == "open" and stem_window.get("closes_on")
            and stem_window["calendar_days_left"] <= stem_warn_days):
        add("URGENT", f"STEM extension filing window closes {stem_window['closes_on']} "
                      f"({stem_window['calendar_days_left']} calendar days left).",
            kind="stem_window_closing", closes_on=stem_window["closes_on"], days_left=stem_window["calendar_days_left"])

    # --- OPT expiry approaching ---
    # [rules.json: warning_thresholds.opt_expiry_warn_days]
    expiry_warn_days = rule_book.get("warning_thresholds.opt_expiry_warn_days")
    days_to_expiry = opt_dates["calendar_days_until_expiry"]
    if days_to_expiry is None:
        pass  # no OPT end date yet (no requested start date entered)
    elif 0 <= days_to_expiry <= expiry_warn_days:
        add("WARNING", f"OPT expires in {days_to_expiry} calendar days ({opt_dates['expiry_date']}).",
            kind="opt_expiring", days=days_to_expiry, expiry_date=opt_dates["expiry_date"])
    elif days_to_expiry < 0:
        add("WARNING", f"OPT expired on {opt_dates['expiry_date']}. Grace period ends "
                       f"{opt_dates['grace_period_end_date']}.",
            kind="opt_expired", expiry_date=opt_dates["expiry_date"], grace_end=opt_dates["grace_period_end_date"])

    # --- DSO recommendation deadline can't be checked ---
    # [rules.json: initial_opt.days_after_dso_recommendation_to_file]
    dso_days = rule_book.get("initial_opt.days_after_dso_recommendation_to_file")
    if not profile.get("dso_recommendation_date"):
        add("INFO", f"Not checked: the I-765 must be filed within {dso_days} calendar days of the DSO "
                    f"recommendation, but the profile has no dso_recommendation_date.",
            kind="dso_not_checked")

    level_order = {"VIOLATION": 0, "URGENT": 1, "WARNING": 2, "INFO": 3}
    return sorted(risks, key=lambda risk: level_order[risk["level"]])


def add_premium_processing_risk(profile, on_date, offer_start_date, opt_dates, processing_estimate,
                                rule_book, add):
    """Explain how a pending application lines up with the offer start (CALENDAR and BUSINESS days)."""
    calendar_days_to_offer = calendar_days_between(on_date, offer_start_date)
    if opt_dates["start_date"]:
        card_start_text = (f"The requested card start date ({opt_dates['start_date']}) does not block "
                           f"this offer, so approval timing is what matters.")
    else:
        card_start_text = ("No requested card start date was entered, so only approval timing is "
                           "compared with the offer.")
    message = (f"Application pending. Offer starts {offer_start_date} ({calendar_days_to_offer} calendar "
               f"days away). {card_start_text}")
    message_before_estimate = message  # an already-paid premium request makes the normal estimate beside the point

    # Normal processing: only from processing_times.json, labeled as an ESTIMATE,
    # worded as a percentile, never as "will be approved by".
    estimated_date = processing_estimate["estimated_approval_date"]
    if processing_estimate["available"]:
        if estimated_date > offer_start_date:
            offer_comparison = (f"{calendar_days_between(offer_start_date, estimated_date)} calendar days "
                                f"AFTER the offer start")
        else:
            offer_comparison = (f"{calendar_days_between(estimated_date, offer_start_date)} calendar days "
                                f"before the offer start")
        share = (f"{processing_estimate['percentile']}% of cases like this are completed within "
                 if processing_estimate["percentile"] is not None else "USCIS's published time is ")
        message += (f" Normal processing ESTIMATE: {share}{processing_estimate['months_estimate']} months "
                    f"(looked up {processing_estimate['looked_up_date'] or 'NOT RECORDED'}), which points "
                    f"to around {estimated_date}, {offer_comparison}.")
    else:
        message += f" Normal processing: {processing_estimate['message']}"

    # Figures for the page's headline (the same ones the message states).
    facts = {"offer_start_date": offer_start_date, "calendar_days_to_offer": calendar_days_to_offer,
             "estimated_date": estimated_date if processing_estimate["available"] else None,
             "estimate_days_after_offer": (calendar_days_between(offer_start_date, estimated_date)
                                           if processing_estimate["available"] else None)}
    if profile.get("premium_processing_paid"):
        requested_on = parse_date(profile.get("premium_requested_date"))
        if requested_on is None:
            add("WARNING", message + " Premium processing has already been paid.", "pending_offer", **facts)
            return
        add_paid_premium_risk(message_before_estimate, requested_on, on_date, offer_start_date, rule_book, add,
                              facts)
        return

    if profile["opt_type"] == "stem_extension":
        # [rules.json: premium_processing.available_for_stem_extension]
        premium_available = rule_book.get("premium_processing.available_for_stem_extension")
    else:
        # [rules.json: premium_processing.available_for_initial_opt]
        premium_available = rule_book.get("premium_processing.available_for_initial_opt")
    # [rules.json: premium_processing.can_upgrade_pending_case]
    can_upgrade_pending = rule_book.get("premium_processing.can_upgrade_pending_case")

    if not (premium_available and can_upgrade_pending):
        add("WARNING", message + " Premium processing isn't available for this case under rules.json.", "pending_offer", **facts)
        return

    # [rules.json: premium_processing.guarantee_business_days]  (BUSINESS days)
    guarantee_business_days = rule_book.get("premium_processing.guarantee_business_days")
    premium_count = add_business_days(on_date, guarantee_business_days, rule_book)
    premium_action_by = premium_count["result_date"]
    # [rules.json: disclaimers.premium_processing]
    premium_disclaimer = rule_book.get("disclaimers.premium_processing")

    holidays_text = ", ".join(str(day) for day in premium_count["holidays_skipped"]) or "none"
    message += (f" If premium processing were requested on {on_date}, USCIS action is guaranteed within "
                f"{guarantee_business_days} BUSINESS days, which ends {premium_action_by} (skipping "
                f"weekends and federal holidays; holidays skipped: {holidays_text}).")
    if premium_count["years_without_holiday_list"]:
        message += (f" rules.json has no holiday list for {premium_count['years_without_holiday_list']}, "
                    f"so the real date may be later.")
    if premium_action_by >= offer_start_date:
        days_late = calendar_days_between(offer_start_date, premium_action_by)
        timing = (f"{days_late} calendar days after the offer start date" if days_late
                  else "on the offer start date itself")
        message += f" That is {timing}, so even premium processing may not finish in time."
        level = "URGENT"
    else:
        margin_calendar_days = calendar_days_between(premium_action_by, offer_start_date)
        message += f" That is {margin_calendar_days} calendar days before the offer start date."
        level = "WARNING"
    if processing_estimate["available"]:
        gap_to_estimate = calendar_days_between(premium_action_by, estimated_date)
        if gap_to_estimate > 0:
            message += (f" The premium processing date is {gap_to_estimate} calendar days earlier than "
                        f"the normal processing estimate.")
        if estimated_date > offer_start_date:
            level = "URGENT"
        message += f" {processing_estimate['caveat']}"
    add(level, f"{message} {premium_disclaimer}", "pending_offer", premium_action_by=premium_action_by, **facts)


def add_paid_premium_risk(message, requested_on, on_date, offer_start_date, rule_book, add, facts):
    """Premium processing already requested: USCIS must act within the guarantee period from that request."""
    # [rules.json: premium_processing.guarantee_business_days]  (BUSINESS days)
    guarantee_business_days = rule_book.get("premium_processing.guarantee_business_days")
    premium_count = add_business_days(requested_on, guarantee_business_days, rule_book)
    premium_action_by = premium_count["result_date"]
    # [rules.json: disclaimers.premium_processing]
    premium_disclaimer = rule_book.get("disclaimers.premium_processing")

    holidays_text = ", ".join(str(day) for day in premium_count["holidays_skipped"]) or "none"
    message += (f" Premium processing was requested on {requested_on}, so USCIS action is guaranteed within "
                f"{guarantee_business_days} BUSINESS days, which ends {premium_action_by} (skipping weekends "
                f"and federal holidays; holidays skipped: {holidays_text}).")
    if premium_count["years_without_holiday_list"]:
        message += (f" rules.json has no holiday list for {premium_count['years_without_holiday_list']}, "
                    f"so the real date may be later.")
    if premium_action_by >= offer_start_date:
        days_late = calendar_days_between(offer_start_date, premium_action_by)
        timing = (f"{days_late} calendar days after the offer start date" if days_late
                  else "on the offer start date itself")
        message += f" That is {timing}, so the start date may need to move."
        level = "URGENT"
    else:
        message += (f" That is {calendar_days_between(premium_action_by, offer_start_date)} calendar days "
                    f"before the offer start date.")
        level = "WARNING"
    if premium_action_by < on_date:
        message += " That date has passed. If USCIS hasn't acted on your case, contact USCIS and your DSO."
    add(level, f"{message} {premium_disclaimer}", "pending_offer", premium_action_by=premium_action_by, **facts)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def get_status(profile, on_date=None, rules=None, processing_times=None):
    """Return one student's full OPT status on a given date (default: demo_check_date)."""
    rule_book = RuleBook(rules if rules is not None else load_rules())
    if processing_times is None:
        processing_times = load_processing_times()  # local file only, no network
    if on_date is None:
        on_date = load_demo_check_date()  # fixed demo date; the UI can pass another
    if isinstance(on_date, str):
        on_date = parse_date(on_date)

    # [rules.json: disclaimers.global]
    status = {
        "student": profile.get("name"),
        "profile_id": profile.get("id"),
        "checked_on": on_date,
        "disclaimer": rule_book.get("disclaimers.global"),
    }

    # Step 1: stop if this is a case the tool doesn't model.
    matched_items, items_without_detector = find_unmodeled_cases(profile, rule_book)
    if matched_items:
        # [rules.json: disclaimers.unhandled_case]
        status["unhandled_case"] = True
        status["unhandled_reasons"] = matched_items
        status["message"] = rule_book.get("disclaimers.unhandled_case")
        return status
    status["unhandled_case"] = False
    status["unmodeled_items_not_auto_detected"] = items_without_detector

    # Step 2: build each piece of the status.
    opt_dates = get_opt_dates(profile, on_date, rule_book)
    unemployment = get_unemployment(profile, on_date, opt_dates, rule_book)
    stem_eligibility = get_stem_eligibility(profile, rule_book)
    filing_windows = get_filing_windows(profile, on_date, opt_dates, stem_eligibility, rule_book)
    processing_estimate = get_normal_processing_estimate(profile, processing_times)
    filing_plan = get_filing_plan(profile, on_date, filing_windows, processing_times, rule_book)
    risks = get_risks(profile, on_date, opt_dates, unemployment, filing_windows,
                      processing_estimate, rule_book)

    status.update({
        "opt": opt_dates,
        "normal_processing_estimate": processing_estimate,
        "unemployment": unemployment,
        "stem_extension": stem_eligibility,
        "filing_windows": filing_windows,
        "filing_plan": filing_plan,
        "risks": risks,
        "unverified_rules_used": rule_book.unverified_rules_used(),
    })
    return status
