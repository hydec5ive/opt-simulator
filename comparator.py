"""
OPT Timeline Simulator: scenario comparator.

What this file does
-------------------
Give it one student profile and a list of scenario names. For each scenario it
returns a dated timeline that can be shown side by side with the others:

  - events:   dated steps in order, each marked ok, warning, or violation
  - months:   total authorized months under that path
  - costs:    itemized dollar amounts from rules.json (never one lump sum)
  - summary:  one factual sentence about the outcome

Ground rules this file follows
------------------------------
1. Every number comes from rules.json or processing_times.json, through the
   engine. No rule value is typed into this file.
2. It DESCRIBES outcomes only. It never ranks scenarios, never picks one, and
   never tells the student what to do.
3. If a scenario needs data that is missing, it names the missing data and
   doesn't guess.
4. DAY TYPES: day counts here are CALENDAR days, except the premium processing
   guarantee, which is BUSINESS days (counted by engine.add_business_days).
"""

from datetime import timedelta

from engine import (
    RuleBook,
    add_business_days,
    calendar_days_between,
    end_of_period,
    get_status,
    load_demo_check_date,
    load_processing_times,
    load_rules,
    parse_date,
)

# Calendar step meaning "the next day". A date convention, not an OPT rule.
ONE_CALENDAR_DAY = timedelta(days=1)

# Event statuses (the only three the comparator uses).
OK = "ok"
WARNING = "warning"
VIOLATION = "violation"

# Plain-English titles for each scenario.
SCENARIO_TITLES = {
    "pay_premium_processing": "Pay for premium processing",
    "negotiate_later_start": "Negotiate a later start date",
    "wait_and_risk_offer": "Wait (no action)",
    "premium_plus_short_delay": "Premium processing + short delay",
    # For a student who has already requested (and paid for) premium processing.
    "keep_offer_date_premium_paid": "Keep your offer date",
    "move_start_to_guarantee": "Move your start to the guarantee date",
    "find_job_within_20_days": "Find a job before the limit",
    "find_job_after_limit": "Find a job after the limit",
    "take_any_qualifying_employment": "Take any qualifying job",
    "switch_employers_later": "Switch to E-Verify employer later",
    "accept_everify_employer": "Accept the E-Verify employer",
    "accept_non_everify_employer": "Accept the non-E-Verify employer",
    "file_now": "File now (or when the window opens)",
    "file_at_window_close": "File on the last allowed day",
}


# ---------------------------------------------------------------------------
# Small building blocks
# ---------------------------------------------------------------------------

# Event kinds: what an event IS, for displays that draw it (the timeline bars in
# app.py). The label stays the human wording; the kind never changes a result.
#   today, filed, opt_start, opt_end, grace_end, premium_requested,
#   approval (premium guarantee date or normal processing ESTIMATE),
#   job_start, original_job_start (moved away), last_day_at_job,
#   unemployment_count, unemployment_limit_day (last day within the limit),
#   unemployment_limit_exceeded, stem_window_opens, stem_deadline,
#   stem_deadline_missed, stem_end

def make_event(event_date, label, status, detail="", kind="other"):
    """Build one timeline event: a date, a short label, a status, optional detail, and its kind."""
    return {"date": event_date, "label": label, "status": status, "detail": detail, "kind": kind}


def new_result(scenario_name):
    """Start an empty result for one scenario."""
    return {
        "scenario": scenario_name,
        "title": SCENARIO_TITLES.get(scenario_name, scenario_name),
        "evaluable": True,
        "missing_data": [],
        "events": [],
        "total_authorized_months": None,
        "months_explanation": "",
        "costs": [],
        "summary": "",
        "notes": [],
        # Plain numbers for headline display (filled in by scenarios that have them).
        "key_figures": {
            "days_vs_offer_start": None,       # CALENDAR days; positive = after the original offer start
            "days_vs_offer_start_date": "",    # which date was compared with the offer start
            "compared_job_start": None,        # the job start date used, when not profile offer_start_date
            "filing_date": None,               # filing-date scenarios: the I-765 filing date used
            "estimated_approval_date": None,   # filing-date scenarios: normal processing ESTIMATE
            "unemployment_days_used": None,    # CALENDAR days used under this path
            "unemployment_days_limit": None,
            "work_start_date": None,           # the date compared with the offer start (named above)
            "job_start_date": None,            # the job start used in this scenario
            "unemployment_limit_exceeded_on": None,  # with no job at all: first day over the limit
        },
    }


def cannot_evaluate(result, missing_items):
    """Mark a scenario as not evaluable and name exactly what data is missing."""
    result["evaluable"] = False
    result["missing_data"].extend(missing_items)
    result["events"] = []
    result["summary"] = "Can't be evaluated. Missing: " + "; ".join(result["missing_data"])
    return result


def fee_line(rule_book, fee_path, description, timing):
    """Return one itemized cost line, with its amount read from rules.json."""
    # [rules.json: fees.<name>.value]
    amount = rule_book.get(fee_path)
    fee_entry = rule_book.rules
    for key in fee_path.split("."):
        fee_entry = fee_entry[key]
    return {
        "item": description,
        "amount_usd": amount,
        "currency": fee_entry.get("currency"),
        "timing": timing,  # "already paid" or "added by this scenario"
        "source": f"rules.json: {fee_path}",
        "verification_status": fee_entry.get("verification_status"),
    }


def missing_cost_line(description, missing_what):
    """Return a cost line whose amount isn't in the data, naming what's missing."""
    return {
        "item": description,
        "amount_usd": None,
        "currency": None,
        "timing": "added by this scenario",
        "source": f"MISSING: {missing_what}",
        "verification_status": None,
    }


def filing_fee_already_paid(profile, rule_book, timing="already paid"):
    """Return the I-765 fee line, based on online vs paper filing ("already paid" unless told otherwise)."""
    filed_online = profile.get("filed_online")
    if filed_online is True:
        # [rules.json: fees.i765_filing_online]
        return fee_line(rule_book, "fees.i765_filing_online", "I-765 filing fee (online)", timing)
    if filed_online is False:
        # [rules.json: fees.i765_filing_paper]
        return fee_line(rule_book, "fees.i765_filing_paper", "I-765 filing fee (paper)", timing)
    return missing_cost_line("I-765 filing fee", "profile field filed_online (online or paper?)")


def initial_opt_months(profile, rule_book):
    """Return the months of the student's current OPT period."""
    if profile["opt_type"] == "stem_extension":
        # [rules.json: stem_extension.duration_months]
        return rule_book.get("stem_extension.duration_months")
    # [rules.json: initial_opt.duration_months]
    return rule_book.get("initial_opt.duration_months")


def months_for_path(profile, rule_book, stem_possible_on_this_path):
    """Return total authorized months on a path, adding the STEM extension only if this path allows it."""
    initial_months = initial_opt_months(profile, rule_book)
    if stem_possible_on_this_path:
        # [rules.json: stem_extension.duration_months]
        stem_months = rule_book.get("stem_extension.duration_months")
        return (initial_months + stem_months,
                f"{initial_months} initial OPT + {stem_months} STEM extension, if the extension is "
                f"applied for and approved")
    return initial_months, f"{initial_months} initial OPT; no STEM extension on this path"


def unemployment_gap(status, job_start_date):
    """CALENDAR days from OPT start to job start, and the total used by then: (gap, used, limit), or None."""
    opt_start = status["opt"]["start_date"]
    unemployment = status["unemployment"]
    if opt_start is None or job_start_date <= opt_start:
        return None
    gap_days = calendar_days_between(opt_start, job_start_date)
    return gap_days, unemployment["unemployment_days_used"] + gap_days, unemployment["unemployment_days_limit"]


def work_can_start(job_start_date, authorized_on=None):
    """The first day work can begin: the job start, or the approval/guarantee date if that is later.

    [rules.json: employment_rules.may_work_before_ead_approved] is false, so the days
    between a job start and a later approval are unemployment days, not work days.
    """
    return max(job_start_date, authorized_on) if authorized_on else job_start_date


def record_unemployment_gap(result, status, job_start_date, authorized_on=None):
    """Copy the unemployment count at the day work can start into key_figures (same count as the event)."""
    gap = unemployment_gap(status, work_can_start(job_start_date, authorized_on))
    if gap:
        result["key_figures"]["unemployment_days_used"] = gap[1]
        result["key_figures"]["unemployment_days_limit"] = gap[2]


def unemployment_gap_event(status, job_start_date, extra_detail="", authorized_on=None, authorized_label=""):
    """Event for the CALENDAR days from OPT start to the day work can start, which count as unemployment.

    That day is the job start, or the approval/guarantee date (authorized_on) when it comes later.
    """
    count_to = work_can_start(job_start_date, authorized_on)
    gap = unemployment_gap(status, count_to)
    if gap is None:
        return None
    opt_start = status["opt"]["start_date"]
    gap_days, days_used_by_job_start, limit = gap
    waits_for_approval = count_to > job_start_date
    if waits_for_approval:
        detail = (f"{gap_days} calendar days from OPT start ({opt_start}) to {count_to} count as unemployment: "
                  f"{days_used_by_job_start} of {limit} days used. The job start is {job_start_date}, but work "
                  f"can't begin before the {authorized_label} ({count_to}).")
    else:
        detail = (f"{gap_days} calendar days from OPT start ({opt_start}) to job start count as "
                  f"unemployment: {days_used_by_job_start} of {limit} days used.")
    if days_used_by_job_start > limit:
        detail = ("OVER THE UNEMPLOYMENT LIMIT. " + detail +
                  f" That is {days_used_by_job_start - limit} days more than the limit. " + extra_detail)
        label = ("UNEMPLOYMENT LIMIT EXCEEDED before work can start" if waits_for_approval
                 else "UNEMPLOYMENT LIMIT EXCEEDED before job start")
        return make_event(count_to, label, VIOLATION, detail.strip(), kind="unemployment_limit_exceeded")
    label = "Unemployment days counted until work can start" if waits_for_approval else \
        "Unemployment days counted at job start"
    return make_event(count_to, label, OK, detail, kind="unemployment_count")


def guarantee_note(deadline):
    """The premium guarantee date is when USCIS must act, not an approval."""
    return (f"Premium processing promises that USCIS acts within the guarantee period, and that action could be "
            f"a request for evidence. So {deadline} is the earliest work could start, not a confirmed approval.")


CARD_MAILING_NOTE = ("Mailing time for the card may add days before work can start. This tool doesn't count "
                     "it; confirm with your DSO.")


def stem_extension_events(profile, status, rule_book):
    """STEM extension events, notes, end date, and fee line for a path with an E-Verify employer."""
    opt = status["opt"]
    stem_window = status["filing_windows"]["stem_extension"]
    events = [make_event(stem_window["opens_on"], "STEM extension filing window opens", OK, kind="stem_window_opens")]
    if stem_window.get("closes_on"):
        events.append(make_event(stem_window["closes_on"], "STEM extension filing deadline", WARNING,
                                 "Must be filed before the current OPT end date.", kind="stem_deadline"))
    # [rules.json: stem_extension.duration_months]
    stem_months = rule_book.get("stem_extension.duration_months")
    stem_end = end_of_period(opt["expiry_date"] + ONE_CALENDAR_DAY, stem_months)
    events.append(make_event(stem_end, "STEM extension ends (if approved)", OK,
                             f"{stem_months} months after the initial OPT end date.", kind="stem_end"))
    # [rules.json: stem_extension.requires_training_plan_form]
    training_form = rule_book.get("stem_extension.requires_training_plan_form")
    # [rules.json: stem_extension.total_unemployment_days_limit]
    stem_unemployment_limit = rule_book.get("stem_extension.total_unemployment_days_limit")
    notes = [
        f"STEM extension also needs training plan form {training_form}, and the job must relate to the degree.",
        f"Unemployment limit becomes {stem_unemployment_limit} days total, counted across initial OPT "
        f"and the extension.",
    ]
    # [rules.json: fees.i765_stem_extension]
    fee = fee_line(rule_book, "fees.i765_stem_extension", "I-765 filing fee (STEM extension)",
                   "added by this scenario")
    return events, notes, stem_end, fee


def common_opt_events(profile, status):
    """Events every scenario shares: filing, check date, OPT start and end, grace period."""
    opt = status["opt"]
    events = []
    filed_date = parse_date(profile.get("application_filed_date"))
    if filed_date:
        events.append(make_event(filed_date, "I-765 filed", OK, kind="filed"))
    # Demo students run on a fixed scenario date; a student's own situation runs on today's date.
    # "custom" is custom_profile.CUSTOM_PROFILE_ID (not imported: custom_profile imports this module).
    today_label = "Check date (today)" if profile.get("id") == "custom" else "Check date (today in this demo)"
    events.append(make_event(status["checked_on"], today_label, OK, kind="today"))
    if opt["start_date"] is None:
        return events  # no requested/planned start date entered: no OPT dates to show
    start_word = ("planned" if profile["application_status"] == "not_filed" else
                  "requested" if opt["expiry_is_expected"] else "approved")
    events.append(make_event(opt["start_date"], f"OPT start ({start_word} card date)", OK, kind="opt_start"))
    end_word = "Expected OPT end" if opt["expiry_is_expected"] else "OPT end (card date)"
    events.append(make_event(opt["expiry_date"], end_word, OK, kind="opt_end"))
    events.append(make_event(opt["grace_period_end_date"], "Grace period ends", OK,
                             "Days to depart, change status, or transfer after OPT ends.", kind="grace_end"))
    return events


def missing_opt_dates(status):
    """Name the missing input when the OPT start and end dates can't be worked out (empty if present)."""
    if status["opt"]["start_date"] is None:
        return ["an OPT start date (requested start date on the application, or the card dates)"]
    return []


# ---------------------------------------------------------------------------
# Pending-application helpers (Arjun's scenarios)
# ---------------------------------------------------------------------------

def check_pending_offer_data(profile, status):
    """Return a list of missing items for the pending-application scenarios (empty if all present)."""
    missing = []
    if profile["application_status"] != "pending":
        missing.append("a pending application (this application is already decided)")
    if not profile.get("offer_start_date"):
        missing.append("profile field offer_start_date")
    return missing + missing_opt_dates(status)


def offer_before_card_start(profile, status):
    """Guard for the premium scenarios: an offer before the OPT start date can't be compared with the guarantee date.

    Work can't begin before the card's start date either, so "days late" against the
    guarantee date alone would understate the wait. Returns the missing item, or [].
    """
    offer_start = parse_date(profile.get("offer_start_date"))
    card_start = status["opt"]["start_date"]
    if offer_start and card_start and offer_start < card_start:
        return [f"an offer start on or after the OPT start date (the offer starts {offer_start}, before "
                f"{card_start}, and work can't begin before the card's start date)"]
    return []


def premium_requested_on(profile, status):
    """The day premium processing is (or was) requested: the student's own date if already paid, else the check date."""
    if profile.get("premium_processing_paid"):
        return parse_date(profile.get("premium_requested_date"))
    return status["checked_on"]


def premium_deadline(profile, status, rule_book):
    """Return the premium processing guarantee date (BUSINESS days), or a list of what's missing."""
    requested_on = premium_requested_on(profile, status)
    if requested_on is None:
        return None, ["the date you requested premium processing"]
    if profile["opt_type"] == "stem_extension":
        # [rules.json: premium_processing.available_for_stem_extension]
        available = rule_book.get("premium_processing.available_for_stem_extension")
    else:
        # [rules.json: premium_processing.available_for_initial_opt]
        available = rule_book.get("premium_processing.available_for_initial_opt")
    # [rules.json: premium_processing.can_upgrade_pending_case]
    can_upgrade = rule_book.get("premium_processing.can_upgrade_pending_case")
    if not (available and can_upgrade):
        return None, ["premium processing marked unavailable for this case in rules.json"]

    # [rules.json: premium_processing.guarantee_business_days]  (BUSINESS days)
    guarantee_business_days = rule_book.get("premium_processing.guarantee_business_days")
    count = add_business_days(requested_on, guarantee_business_days, rule_book)
    return {
        "requested_on": requested_on,
        "deadline": count["result_date"],
        "guarantee_business_days": guarantee_business_days,
        "holidays_skipped": count["holidays_skipped"],
        "years_without_holiday_list": count["years_without_holiday_list"],
    }, []


def premium_events_and_cost(profile, status, rule_book, premium):
    """Events and the fee line for premium processing: requested on the check date, or already paid."""
    paid = bool(profile.get("premium_processing_paid"))
    holidays_text = ", ".join(str(day) for day in premium["holidays_skipped"]) or "none"
    detail = (f"{premium['guarantee_business_days']} BUSINESS days after the request, skipping weekends "
              f"and federal holidays (skipped: {holidays_text}).")
    if premium["years_without_holiday_list"]:
        detail += (f" No holiday list in rules.json for {premium['years_without_holiday_list']}; "
                   f"the real date may be later.")
    # [rules.json: disclaimers.premium_processing]
    detail += " " + rule_book.get("disclaimers.premium_processing")
    events = [
        make_event(premium["requested_on"], "Premium processing requested", OK,
                   "The date you entered for your premium processing request." if paid else
                   "Assumes the I-907 is filed on the check date and linked to the pending I-765.",
                   kind="premium_requested"),
        make_event(premium["deadline"], "Premium guarantee date (USCIS action)", OK, detail,
                   kind="approval"),
    ]
    # [rules.json: fees.premium_processing_i907]
    cost = fee_line(rule_book, "fees.premium_processing_i907", "Premium processing fee (I-907)",
                    "already paid" if paid else "added by this scenario")
    return events, cost


def offer_start_event(job_start_date, decision_date, decision_label, moved_from=None):
    """Event for the job start, marked by whether the decision date falls on or before it."""
    label = "Job start (moved)" if moved_from else "Job start (offer date)"
    if decision_date <= job_start_date:
        status = OK
        detail = f"{decision_label} ({decision_date}) is on or before this date."
    else:
        status = WARNING
        detail = (f"{decision_label} ({decision_date}) is {calendar_days_between(job_start_date, decision_date)} "
                  f"calendar days AFTER this date. Work can't begin before the EAD is approved.")
    if moved_from:
        detail = (f"Moved {calendar_days_between(moved_from, job_start_date)} calendar days later than "
                  f"the original {moved_from}. " + detail)
    return make_event(job_start_date, label, status, detail, kind="job_start")


def normal_estimate_event(estimate):
    """Event for the 80th-percentile-style normal processing date, always labeled an ESTIMATE."""
    percentile = estimate.get("percentile")
    share = (f"{percentile}% of cases like this are completed within {estimate['months_estimate']} months"
             if percentile is not None else
             f"USCIS's published time is {estimate['months_estimate']} months")
    return make_event(estimate["estimated_approval_date"], "Normal processing ESTIMATE", WARNING,
                      f"{share} (looked up {estimate['looked_up_date'] or 'NOT RECORDED'}). "
                      f"{estimate['caveat']}", kind="approval")


def missing_estimate_items(estimate):
    """Name what is missing when no normal processing estimate is available."""
    return [f"normal processing estimate ({estimate['message']})"]


# ---------------------------------------------------------------------------
# Approval timing (applications not approved yet)
# ---------------------------------------------------------------------------
# USCIS Policy Manual, Vol 2, Part F, Ch 5 (https://uscis.gov/es/node/92821): post-completion OPT
# starts on the approval date or the requested start date, whichever is later. Approval isn't one
# date: it can come any day from approval_from (the check date, or the filing date) up to
# approval_by (the premium guarantee date, or the normal processing ESTIMATE). CALENDAR days.

SAFE = "safe"                # within the rules whatever the approval date
DEPENDS = "depends"          # within the rules only if approval comes inside a window
FAILS_LATE = "fails_late"    # approval can come after the job start: the offer can start before approval
FAILS_LIMIT = "fails_limit"  # over the unemployment limit even with the latest approval


def approval_timing(status, job_start, approval_from, approval_by, approval_label, percentile=None):
    """Classify one option by approval timing, with the card start and unemployment ranges it implies."""
    requested = status["opt"]["start_date"]
    unemployment = status["unemployment"]
    used, limit = unemployment["unemployment_days_used"], unemployment["unemployment_days_limit"]
    approval_by = max(approval_by, approval_from)  # a guarantee date already passed: approval is still to come
    card_from, card_to = max(requested, approval_from), max(requested, approval_by)

    def days_used_by_job_start(card_start):
        return used + max(0, calendar_days_between(card_start, job_start))

    timing = {"requested_start": requested, "approval_from": approval_from, "approval_by": approval_by,
              "approval_label": approval_label, "percentile": percentile,
              "card_from": card_from, "card_to": card_to, "job_start": job_start, "limit": limit,
              "unemployment_min": days_used_by_job_start(card_to),
              "unemployment_max": days_used_by_job_start(card_from),
              "window_from": None, "window_to": None, "days_late": 0}
    if approval_by > job_start:
        timing.update(result=FAILS_LATE, days_late=calendar_days_between(job_start, approval_by))
        return timing
    # The card has to start on or after this day for the days before the job start to fit in the limit.
    earliest_card_start = job_start - timedelta(days=limit - used)
    if card_from >= earliest_card_start:
        timing["result"] = SAFE
    elif card_to < earliest_card_start:
        timing["result"] = FAILS_LIMIT
    else:  # the requested start is too early, so approval has to come on or after earliest_card_start
        timing.update(result=DEPENDS, window_from=earliest_card_start, window_to=approval_by)
    return timing


def apply_timing(result, timing):
    """Record an approval-timing classification in a result: key figures, the count event, card-date notes."""
    figures = result["key_figures"]
    figures["timing"] = timing
    figures["unemployment_days_used"] = timing["unemployment_max"]
    figures["unemployment_days_min"] = timing["unemployment_min"]
    figures["unemployment_days_limit"] = timing["limit"]
    figures["job_start_date"] = timing["job_start"]
    figures["work_start_date"] = timing["approval_by"] if timing["result"] == FAILS_LATE else timing["job_start"]
    later_of = (f"The card starts on the later of this date and the approval date (USCIS Policy Manual, Vol 2, "
                f"Part F, Ch 5), so between {timing['card_from']} and {timing['card_to']}; the end date moves "
                f"with it.")
    for event in result["events"]:
        if event.get("kind") == "opt_start":
            event["detail"] = later_of
    low, high, limit = timing["unemployment_min"], timing["unemployment_max"], timing["limit"]
    count = f"{low} of {limit}" if low == high else f"{low} to {high} of {limit}"
    depends_on = ("" if low == high else
                  f", depending on the approval date: the card starts on the later of {timing['requested_start']} "
                  f"and the approval date")
    if timing["result"] == FAILS_LIMIT:
        result["events"].append(make_event(
            timing["job_start"], "UNEMPLOYMENT LIMIT EXCEEDED before job start", VIOLATION,
            f"OVER THE UNEMPLOYMENT LIMIT. {count} days by the job start even if approval comes on "
            f"{timing['approval_by']}{depends_on}.", kind="unemployment_limit_exceeded"))
    elif timing["result"] in (SAFE, DEPENDS):
        result["events"].append(make_event(
            timing["job_start"], "Unemployment days counted at job start", OK,
            f"{count} days by the job start{depends_on}.", kind="unemployment_count"))
    if timing["result"] == DEPENDS:
        result["events"].append(make_event(
            timing["window_from"], "Earliest approval that keeps you within the limit", WARNING,
            f"Approval between {timing['window_from']} and {timing['window_to']} keeps the days before the "
            f"{timing['job_start']} job start within the {limit}-day limit. An earlier approval starts the card "
            f"sooner (as early as {timing['card_from']}), and up to {high} days would count.",
            kind="approval_window_opens"))


def pending_approval(profile, status, rule_book):
    """For a pending application in a scenario that takes no action: when approval can come.

    Returns (approval_from, approval_by, label, percentile, approval event) or a list of what's missing;
    None when the application is already approved (fixed card dates). Premium processing already paid:
    the guarantee date; otherwise the normal processing ESTIMATE.
    """
    if profile.get("application_status") != "pending":
        return None
    if profile.get("premium_processing_paid"):
        premium, missing = premium_deadline(profile, status, rule_book)
        if missing:
            return missing
        event = make_event(premium["deadline"], "Premium guarantee date (USCIS action)", OK,
                           rule_book.get("disclaimers.premium_processing"), kind="approval")
        return status["checked_on"], premium["deadline"], "premium guarantee date", None, event
    estimate = status["normal_processing_estimate"]
    if not estimate["available"]:
        return missing_estimate_items(estimate)
    return (status["checked_on"], estimate["estimated_approval_date"], "normal processing ESTIMATE",
            estimate.get("percentile"), normal_estimate_event(estimate))


def apply_pending_timing(result, status, job_start, approval):
    """Approval timing for a job start in a no-action scenario; returns the timing (or None)."""
    if not isinstance(approval, tuple):
        return None
    approval_from, approval_by, label, percentile, event = approval
    timing = approval_timing(status, job_start, approval_from, approval_by, label, percentile)
    result["events"].append(event)
    for job_event in result["events"]:
        if job_event.get("kind") == "job_start" and job_event["date"] == job_start and approval_by > job_start:
            job_event["status"] = WARNING
            job_event["detail"] = (f"The {label} ({approval_by}) is {calendar_days_between(job_start, approval_by)} "
                                   f"calendar days AFTER this date. Work can't begin before the EAD is approved.")
    apply_timing(result, timing)
    figures = result["key_figures"]
    figures["days_vs_offer_start"] = calendar_days_between(job_start, approval_by)
    figures["days_vs_offer_start_date"] = label
    figures["compared_job_start"] = job_start
    return timing


def timing_sentence(timing):
    """One sentence on what approval timing means for this option (empty when it is safe)."""
    if timing["result"] == DEPENDS:
        return (f" Within the rules only if approval comes between {timing['window_from']} and "
                f"{timing['window_to']}.")
    if timing["result"] == FAILS_LATE:
        return (f" Approval can come any day up to the {timing['approval_label']}, so the offer can start "
                f"before approval.")
    if timing["result"] == FAILS_LIMIT:
        return (f" Even if approval comes on {timing['approval_by']}, {timing['unemployment_min']} unemployment "
                f"days pass before the job start, over the {timing['limit']}-day limit.")
    return ""


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

def scenario_pay_premium_processing(profile, status, rule_book, name="pay_premium_processing"):
    """Premium processing requested on the check date (or already requested); job start stays on the offer date."""
    result = new_result(name)
    missing = check_pending_offer_data(profile, status)
    missing = missing or offer_before_card_start(profile, status)
    premium, premium_missing = (None, []) if missing else premium_deadline(profile, status, rule_book)
    if missing or premium_missing:
        return cannot_evaluate(result, missing + premium_missing)

    offer_start = parse_date(profile["offer_start_date"])
    events, premium_cost = premium_events_and_cost(profile, status, rule_book, premium)
    result["events"] = common_opt_events(profile, status) + events
    result["events"].append(offer_start_event(offer_start, premium["deadline"], "Premium guarantee date"))
    result["notes"] += [guarantee_note(premium["deadline"]), CARD_MAILING_NOTE]

    result["costs"] = [filing_fee_already_paid(profile, rule_book), premium_cost]
    stem_possible = status["stem_extension"]["eligible"] is True
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, stem_possible)

    gap = calendar_days_between(offer_start, premium["deadline"])
    relation = (f"{gap} calendar days after" if gap > 0 else
                "on" if gap == 0 else f"{-gap} calendar days before")
    result["key_figures"]["days_vs_offer_start"] = gap
    result["key_figures"]["days_vs_offer_start_date"] = "premium guarantee date"
    timing = approval_timing(status, offer_start, status["checked_on"], premium["deadline"], "premium guarantee date")
    apply_timing(result, timing)
    result["summary"] = (f"Premium guarantee date {premium['deadline']} is {relation} the {offer_start} "
                         f"job start." + timing_sentence(timing))
    return result


def scenario_negotiate_later_start(profile, status, rule_book):
    """No premium; job start moves to the later of the card start and the normal processing estimate."""
    result = new_result("negotiate_later_start")
    missing = check_pending_offer_data(profile, status)
    estimate = status["normal_processing_estimate"]
    if not missing and not estimate["available"]:
        missing += missing_estimate_items(estimate)
    if missing:
        return cannot_evaluate(result, missing)

    offer_start = parse_date(profile["offer_start_date"])
    card_start = status["opt"]["start_date"]
    # Earliest date the engine computes: not before the card start, not before the estimate.
    new_start = max(card_start, estimate["estimated_approval_date"], offer_start)
    days_later = calendar_days_between(offer_start, new_start)

    result["events"] = common_opt_events(profile, status)
    result["events"].append(make_event(offer_start, "Original offer start (moved away)", OK,
                                       "Job start is moved off this date in this scenario.",
                                       kind="original_job_start"))
    result["events"].append(normal_estimate_event(estimate))
    result["events"].append(offer_start_event(new_start, estimate["estimated_approval_date"],
                                              "Normal processing estimate", moved_from=offer_start))
    # The card starts on the later of the requested start and approval, so the count depends on when
    # approval comes (any day up to the ESTIMATE).
    timing = approval_timing(status, new_start, status["checked_on"], estimate["estimated_approval_date"],
                             "normal processing ESTIMATE", estimate.get("percentile"))
    apply_timing(result, timing)
    if timing["result"] != SAFE:
        for event in result["events"]:
            if event["label"] == "Job start (moved)":
                event["status"] = WARNING
                event["detail"] += timing_sentence(timing)

    result["costs"] = [filing_fee_already_paid(profile, rule_book)]
    stem_possible = status["stem_extension"]["eligible"] is True
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, stem_possible)
    result["notes"].append(
        f"{estimate['percentile']}% is a percentile: some cases take longer than "
        f"{estimate['months_estimate']} months." if estimate.get("percentile") is not None else
        "The published time isn't a guarantee.")

    result["key_figures"]["days_vs_offer_start"] = days_later
    result["key_figures"]["days_vs_offer_start_date"] = "moved job start"
    result["summary"] = (f"Job start moves {days_later} calendar days later, from {offer_start} to "
                         f"{new_start} (the normal processing ESTIMATE date); no added fees."
                         + timing_sentence(timing))
    return result


def scenario_wait_and_risk_offer(profile, status, rule_book):
    """No action: the normal processing estimate shown against the unchanged offer start."""
    result = new_result("wait_and_risk_offer")
    missing = check_pending_offer_data(profile, status)
    estimate = status["normal_processing_estimate"]
    if not missing and not estimate["available"]:
        missing += missing_estimate_items(estimate)
    if missing:
        return cannot_evaluate(result, missing)

    offer_start = parse_date(profile["offer_start_date"])
    result["events"] = common_opt_events(profile, status)
    result["events"].append(normal_estimate_event(estimate))
    result["events"].append(offer_start_event(offer_start, estimate["estimated_approval_date"],
                                              "Normal processing estimate"))

    estimate_date = estimate["estimated_approval_date"]
    # The card starts on the later of the requested start and approval; approval can come any day
    # up to the ESTIMATE, which is after the offer start here, so the offer can start before approval.
    timing = approval_timing(status, offer_start, status["checked_on"], estimate_date,
                             "normal processing ESTIMATE", estimate.get("percentile"))

    result["costs"] = [filing_fee_already_paid(profile, rule_book)]
    stem_possible = status["stem_extension"]["eligible"] is True
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, stem_possible)
    result["notes"].append("Whether the employer holds the offer past its start date is not modeled.")
    if estimate_date > offer_start:
        result["notes"].append(CARD_MAILING_NOTE)

    gap = calendar_days_between(offer_start, estimate_date)
    relation = (f"{gap} calendar days after" if gap > 0 else
                "on" if gap == 0 else f"{-gap} calendar days before")
    result["key_figures"]["days_vs_offer_start"] = gap
    result["key_figures"]["days_vs_offer_start_date"] = "normal processing ESTIMATE"
    apply_timing(result, timing)
    result["summary"] = (f"Normal processing ESTIMATE {estimate_date} is {relation} the {offer_start} job start; "
                         f"no added fees." + timing_sentence(timing))
    return result


def scenario_premium_plus_short_delay(profile, status, rule_book, name="premium_plus_short_delay"):
    """Premium processing on the check date (or already requested), and the job start moved to the guarantee date."""
    result = new_result(name)
    missing = check_pending_offer_data(profile, status)
    missing = missing or offer_before_card_start(profile, status)
    premium, premium_missing = (None, []) if missing else premium_deadline(profile, status, rule_book)
    if missing or premium_missing:
        return cannot_evaluate(result, missing + premium_missing)

    offer_start = parse_date(profile["offer_start_date"])
    new_start = max(offer_start, premium["deadline"])
    days_later = calendar_days_between(offer_start, new_start)

    events, premium_cost = premium_events_and_cost(profile, status, rule_book, premium)
    result["events"] = common_opt_events(profile, status) + events
    if days_later:
        result["events"].append(make_event(offer_start, "Original offer start (moved away)", OK,
                                           "Job start is moved off this date in this scenario.",
                                       kind="original_job_start"))
    result["events"].append(offer_start_event(new_start, premium["deadline"], "Premium guarantee date",
                                              moved_from=offer_start if days_later else None))
    result["notes"] += [guarantee_note(premium["deadline"]), CARD_MAILING_NOTE]

    result["costs"] = [filing_fee_already_paid(profile, rule_book), premium_cost]
    stem_possible = status["stem_extension"]["eligible"] is True
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, stem_possible)
    result["key_figures"]["days_vs_offer_start"] = days_later
    result["key_figures"]["days_vs_offer_start_date"] = "moved job start (premium guarantee date)"
    timing = approval_timing(status, new_start, status["checked_on"], premium["deadline"], "premium guarantee date")
    apply_timing(result, timing)
    result["summary"] = (f"Premium processing requested {premium['requested_on']}; job start moves {days_later} "
                         f"calendar days later, from {offer_start} to {new_start}, the premium guarantee date."
                         + timing_sentence(timing))
    return result


def check_unemployed_data(profile, status):
    """Return a list of missing items for the unemployment-clock scenarios (empty if all present)."""
    missing = []
    if profile.get("employment_status") != "unemployed":
        missing.append("an unemployed student (profile employment_status is not 'unemployed')")
    elif not status["unemployment"]["clock_running"]:
        missing.append("an active OPT period with the unemployment clock running")
    if profile.get("unemployment_days_as_of") is None:
        missing.append("profile field unemployment_days_as_of")
    unemployment = status["unemployment"]
    if unemployment["unemployment_days_used"] > unemployment["unemployment_days_limit"]:
        # Guard: these scenarios are about staying within the limit, which has already passed.
        missing.append(f"unemployment days left (the {unemployment['unemployment_days_used']} days used are "
                       f"already over the {unemployment['unemployment_days_limit']}-day limit)")
    return missing


def unemployment_check_date_event(status, rule_book):
    """Event for where the unemployment count stands on the check date (CALENDAR days)."""
    unemployment = status["unemployment"]
    # [rules.json: warning_thresholds.unemployment_days_remaining_warn]  (same threshold the engine uses)
    warn_threshold = rule_book.get("warning_thresholds.unemployment_days_remaining_warn")
    return make_event(status["checked_on"], "Unemployment count on check date",
                      WARNING if unemployment["unemployment_days_remaining"] <= warn_threshold else OK,
                      f"{unemployment['unemployment_days_used']} of {unemployment['unemployment_days_limit']} "
                      f"days used, {unemployment['unemployment_days_remaining']} left.",
                      kind="unemployment_count")


def scenario_find_job_within_limit(profile, status, rule_book):
    """A qualifying job starts on the last day before the unemployment limit is exceeded."""
    result = new_result("find_job_within_20_days")
    missing = check_unemployed_data(profile, status)
    if missing:
        return cannot_evaluate(result, missing)

    unemployment = status["unemployment"]
    limit = unemployment["unemployment_days_limit"]
    job_start = unemployment["limit_reached_on_if_still_unemployed"]
    result["events"] = common_opt_events(profile, status)
    result["events"].append(unemployment_check_date_event(status, rule_book))
    result["events"].append(make_event(job_start, "Qualifying job starts (latest day)", WARNING,
                                       f"{limit} of {limit} unemployment days used, 0 left. The clock "
                                       f"stops while qualifying employment continues.", kind="job_start"))

    result["costs"] = [filing_fee_already_paid(profile, rule_book)]
    stem_possible = status["stem_extension"]["eligible"] is True
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, stem_possible)
    result["notes"].append(f"Job start set to the latest date the remaining "
                           f"{unemployment['unemployment_days_remaining']} days allow; an earlier start "
                           f"leaves more days unused.")
    # [rules.json: employment_rules.minimum_hours_per_week_to_count_as_employed]
    min_hours = rule_book.get("employment_rules.minimum_hours_per_week_to_count_as_employed")
    result["notes"].append(f"Qualifying means at least {min_hours} hours per week and related to the degree.")
    result["key_figures"]["unemployment_days_used"] = limit
    result["key_figures"]["unemployment_days_limit"] = limit
    result["key_figures"]["job_start_date"] = job_start
    result["summary"] = (f"A qualifying job starting by {job_start} keeps unemployment at or under "
                         f"{limit} days; OPT runs to {status['opt']['expiry_date']}.")
    return result


def scenario_find_job_after_limit(profile, status, rule_book):
    """No qualifying job until after the unemployment limit is exceeded."""
    result = new_result("find_job_after_limit")
    missing = check_unemployed_data(profile, status)
    if missing:
        return cannot_evaluate(result, missing)

    unemployment = status["unemployment"]
    limit = unemployment["unemployment_days_limit"]
    last_day = unemployment["limit_reached_on_if_still_unemployed"]
    exceeded_on = last_day + ONE_CALENDAR_DAY
    days_used_on_exceeded_date = limit + ONE_CALENDAR_DAY.days  # one CALENDAR day past the limit
    result["events"] = common_opt_events(profile, status)
    result["events"].append(unemployment_check_date_event(status, rule_book))
    result["events"].append(make_event(last_day, "Last unemployment day within limit", WARNING,
                                       f"{limit} of {limit} unemployment days used.",
                                       kind="unemployment_limit_day"))
    result["events"].append(make_event(exceeded_on, "Unemployment limit exceeded", VIOLATION,
                                       f"{days_used_on_exceeded_date} of {limit} days. rules.json doesn't model what "
                                       f"happens after this. Speak with your DSO.",
                                       kind="unemployment_limit_exceeded"))
    # The card end date is still printed, but the limit was exceeded first.
    for event in result["events"]:
        if event["label"] in ("OPT end (card date)", "Grace period ends"):
            event["status"] = WARNING
            event["detail"] = (event["detail"] + " " if event["detail"] else "") + \
                f"Unemployment limit was already exceeded on {exceeded_on}."

    result["costs"] = [filing_fee_already_paid(profile, rule_book)]
    result["total_authorized_months"], _ = months_for_path(profile, rule_book, False)
    result["months_explanation"] = (f"{result['total_authorized_months']} months printed on the card; the "
                                    f"limit is exceeded on {exceeded_on}, and rules.json doesn't model "
                                    f"what happens next")
    result["key_figures"]["unemployment_days_used"] = days_used_on_exceeded_date
    result["key_figures"]["unemployment_days_limit"] = limit
    result["summary"] = (f"Without a qualifying job by {last_day}, unemployment exceeds the {limit}-day "
                         f"limit on {exceeded_on}.")
    return result


def find_offer(profile, everify_value):
    """Return the first competing offer with the given E-Verify status, or None."""
    for offer in profile.get("competing_offers", []):
        if offer.get("everify") is everify_value:
            return offer
    return None


def scenario_accept_employer(profile, status, rule_book, everify_value):
    """Accept the competing offer whose E-Verify status matches, and show total authorized time."""
    name = "accept_everify_employer" if everify_value else "accept_non_everify_employer"
    result = new_result(name)
    offer = find_offer(profile, everify_value)
    missing = []
    if offer is None:
        missing.append(f"a competing offer with everify = {str(everify_value).lower()}")
    elif not offer.get("start_date"):
        missing.append(f"start_date for the {offer['employer']} offer")
    missing += missing_opt_dates(status)
    approval = None if missing else pending_approval(profile, status, rule_book)
    if isinstance(approval, list):
        missing += approval
    if missing:
        return cannot_evaluate(result, missing)

    job_start = parse_date(offer["start_date"])
    opt = status["opt"]
    result["events"] = common_opt_events(profile, status)
    result["events"].append(make_event(job_start, f"Job start at {offer['employer']}", OK, kind="job_start"))
    if approval is None:  # approved: fixed card dates
        gap_event = unemployment_gap_event(status, job_start)
        if gap_event:
            result["events"].append(gap_event)
    result["costs"] = [filing_fee_already_paid(profile, rule_book)]

    # [rules.json: stem_extension.employer_must_be_everify]
    everify_required = rule_book.get("stem_extension.employer_must_be_everify")
    stem_possible = bool(profile.get("stem_designated")) and (everify_value or not everify_required)

    if stem_possible:
        stem_events, stem_notes, stem_end, stem_fee = stem_extension_events(profile, status, rule_book)
        # Grace period applies after the last authorized day, so drop the initial-OPT one.
        result["events"] = [event for event in result["events"] if event["label"] != "Grace period ends"]
        result["events"] += stem_events
        result["notes"] += stem_notes
        result["costs"].append(stem_fee)
    elif not profile.get("stem_designated"):
        result["notes"].append(f"No STEM extension on this path: the degree ({profile.get('major')}) is "
                               f"not marked STEM-designated.")
    else:
        result["notes"].append(f"{offer['employer']} is not enrolled in E-Verify, so no STEM extension "
                               f"through this employer.")

    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, stem_possible)
    result["key_figures"]["job_start_date"] = job_start
    timing = apply_pending_timing(result, status, job_start, approval)
    if timing is None:
        record_unemployment_gap(result, status, job_start)
    last_day = stem_end if stem_possible else opt["expiry_date"]
    result["summary"] = (f"{offer['employer']}: {result['total_authorized_months']} total authorized months, "
                         f"through {last_day}" + (" if the STEM extension is approved." if stem_possible else ".")
                         + (timing_sentence(timing) if timing else ""))
    if timing:
        result["notes"].append("The OPT and STEM dates assume the card starts on the requested start date; a "
                               "later approval moves them later by the same number of days.")
    return result


def scenario_take_any_qualifying_employment(profile, status, rule_book, options=None):
    """Any job meeting the minimum-hours rule (and related to the degree) starts by the limit date."""
    options = options or {}
    result = new_result("take_any_qualifying_employment")
    missing = check_unemployed_data(profile, status)
    if missing:
        return cannot_evaluate(result, missing)

    unemployment = status["unemployment"]
    limit = unemployment["unemployment_days_limit"]
    limit_date = unemployment["limit_reached_on_if_still_unemployed"]
    # Job start: from options (e.g. set in the UI), otherwise the latest day the limit allows.
    job_start = parse_date(options.get("job_start_date")) or limit_date
    days_used_at_start = unemployment["unemployment_days_used"] + calendar_days_between(status["checked_on"], job_start)

    # [rules.json: employment_rules.minimum_hours_per_week_to_count_as_employed]
    min_hours = rule_book.get("employment_rules.minimum_hours_per_week_to_count_as_employed")
    hours_note = rule_book.rules["employment_rules"]["minimum_hours_per_week_to_count_as_employed"].get("note", "")
    # [rules.json: employment_rules.employment_must_relate_to_degree]
    must_relate = rule_book.get("employment_rules.employment_must_relate_to_degree")
    # [rules.json: employment_rules.unpaid_work_can_count]
    unpaid_rule = rule_book.get("employment_rules.unpaid_work_can_count")
    unpaid_status = rule_book.rules["employment_rules"]["unpaid_work_can_count"].get("verification_status")

    conditions = f"at least {min_hours} hours per week"
    if must_relate:
        conditions += f" and related to their degree ({profile.get('major')})"

    result["key_figures"]["unemployment_days_used"] = days_used_at_start
    result["key_figures"]["unemployment_days_limit"] = limit
    result["key_figures"]["job_start_date"] = job_start
    result["events"] = common_opt_events(profile, status)
    result["events"].append(unemployment_check_date_event(status, rule_book))
    if days_used_at_start > limit:
        result["events"].append(make_event(job_start, "Job starts AFTER the limit was exceeded", VIOLATION,
                                           f"{days_used_at_start} of {limit} unemployment days used by this date.",
                                           kind="job_start"))
        result["summary"] = (f"A job starting {job_start} comes after the {limit}-day limit is exceeded "
                             f"({days_used_at_start} of {limit} days).")
    else:
        result["events"].append(make_event(
            job_start, "Any qualifying job starts; unemployment clock stops", OK if job_start < limit_date else WARNING,
            f"Counts only if the job is {conditions}. Clock stops at {days_used_at_start} of {limit} days "
            f"and stays there while that employment continues.", kind="job_start"))
        result["summary"] = (f"Any job of {conditions}, starting {job_start}, stops the unemployment clock "
                             f"at {days_used_at_start} of {limit} days; OPT runs to {status['opt']['expiry_date']}.")

    result["notes"].append(f"Below {min_hours} hours per week: {hours_note}")
    if must_relate:
        result["notes"].append("rules.json requires the employment to relate to the degree. Any job "
                               "outside the field may not count.")
    result["notes"].append(f"Unpaid work: rules.json marks this {unpaid_rule} ({unpaid_status}). Check with the DSO.")
    result["notes"].append("Self-employment and volunteer work are not modeled by this tool.")
    if not options.get("job_start_date"):
        result["notes"].append(f"Job start set to the latest date the remaining "
                               f"{unemployment['unemployment_days_remaining']} days allow; it can be changed.")

    result["costs"] = [filing_fee_already_paid(profile, rule_book)]
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, False)
    return result


def scenario_switch_employers_later(profile, status, rule_book, options=None):
    """Start at the non-E-Verify employer, then switch to an E-Verify employer before the STEM deadline."""
    options = options or {}
    result = new_result("switch_employers_later")
    first_offer = find_offer(profile, False)
    missing = []
    if first_offer is None or not first_offer.get("start_date"):
        missing.append("a competing offer with everify = false and a start_date")
    if not profile.get("stem_designated"):
        missing.append("a STEM-designated degree (profile stem_designated is not true)")
    missing += missing_opt_dates(status)
    approval = None if missing else pending_approval(profile, status, rule_book)
    if isinstance(approval, list):
        missing += approval
    if missing:
        return cannot_evaluate(result, missing)

    opt = status["opt"]
    unemployment = status["unemployment"]
    # During initial OPT the initial limit applies.
    limit = unemployment["unemployment_days_limit"]
    first_start = parse_date(first_offer["start_date"])
    days_used_before_first_job = unemployment["unemployment_days_used"] + calendar_days_between(opt["start_date"], first_start)
    if approval is not None:  # pending: the card starts on the later of the requested start and approval
        first_timing = approval_timing(status, first_start, *approval[:4])
        days_used_before_first_job = first_timing["unemployment_max"]  # the most it can be, for the switch
    days_left_for_switch = limit - days_used_before_first_job

    stem_events, stem_notes, stem_end, stem_fee = stem_extension_events(profile, status, rule_book)
    stem_deadline = status["filing_windows"]["stem_extension"].get("closes_on")

    result["events"] = [event for event in common_opt_events(profile, status) if event["label"] != "Grace period ends"]
    result["events"].append(make_event(first_start, f"Job start at {first_offer['employer']} (not E-Verify)", OK,
                                       "No STEM extension is possible through this employer.", kind="job_start"))
    if approval is None:  # approved: fixed card dates
        gap_event = unemployment_gap_event(status, first_start)
        if gap_event:
            result["events"].append(gap_event)
    result["events"] += stem_events
    result["notes"] += stem_notes
    result["key_figures"]["job_start_date"] = first_start
    timing = apply_pending_timing(result, status, first_start, approval)
    if timing is None:
        record_unemployment_gap(result, status, first_start)
    result["notes"].append(f"The STEM application needs an E-Verify employer, and must be filed by "
                           f"{stem_deadline}.")

    last_day_first_job = parse_date(options.get("last_day_at_first_employer"))
    new_employer_start = parse_date(options.get("new_employer_start_date"))
    new_employer = options.get("new_employer_name", "the E-Verify employer")

    if not (last_day_first_job and new_employer_start):
        # No switch dates: show the limits the switch has to fit inside.
        result["missing_data"].append("switch dates (last_day_at_first_employer, new_employer_start_date) "
                                      "are not in the profile, so the gap isn't dated")
        result["notes"].append(f"Between jobs, every CALENDAR day without qualifying employment counts as "
                               f"unemployment. {days_left_for_switch} of {limit} days are left after the "
                               f"{days_used_before_first_job} days before {first_offer['employer']} starts.")
        result["costs"] = [filing_fee_already_paid(profile, rule_book), stem_fee]
        result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, True)
        result["summary"] = (f"Extension stays possible if the E-Verify job starts by {stem_deadline} and the "
                             f"gap between jobs is no more than {days_left_for_switch} calendar days; switch "
                             f"dates aren't in the profile." + (timing_sentence(timing) if timing else ""))
        return result

    # Unemployed days between jobs: the days strictly between the last day worked
    # and the first day at the new job (CALENDAR days).
    gap_between_jobs = calendar_days_between(last_day_first_job, new_employer_start) - ONE_CALENDAR_DAY.days
    total_days_used = days_used_before_first_job + max(gap_between_jobs, 0)
    over_limit = total_days_used > limit
    result["key_figures"]["unemployment_days_used"] = total_days_used
    result["key_figures"]["unemployment_days_limit"] = limit
    if timing:  # the fewest days: the latest card start, plus the gap between jobs
        result["key_figures"]["unemployment_days_min"] = timing["unemployment_min"] + max(gap_between_jobs, 0)
    after_deadline = stem_deadline is not None and new_employer_start > stem_deadline

    result["events"].append(make_event(last_day_first_job, f"Last day at {first_offer['employer']}", OK,
                                           kind="last_day_at_job"))
    result["events"].append(make_event(
        new_employer_start, f"Job start at {new_employer} (E-Verify)", VIOLATION if over_limit else OK,
        f"{gap_between_jobs} calendar days between jobs count as unemployment: {total_days_used} of {limit} "
        f"days used." + (" That is more than the limit." if over_limit else ""), kind="job_start"))
    if after_deadline:
        result["events"].append(make_event(new_employer_start, "E-Verify job starts after STEM filing deadline",
                                           VIOLATION, f"The STEM application had to be filed by {stem_deadline}.",
                                           kind="stem_deadline_missed"))

    stem_still_possible = not (over_limit or after_deadline)
    result["costs"] = [filing_fee_already_paid(profile, rule_book)] + ([stem_fee] if stem_still_possible else [])
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book,
                                                                                      stem_still_possible)
    if stem_still_possible:
        result["summary"] = (f"The switch costs {gap_between_jobs} unemployment days ({total_days_used} of {limit} "
                             f"used); the E-Verify job starts by {stem_deadline}, so the STEM extension is still "
                             f"possible.")
    else:
        reason = "the unemployment limit is exceeded" if over_limit else "the E-Verify job starts after the STEM deadline"
        result["summary"] = (f"The switch costs {gap_between_jobs} unemployment days ({total_days_used} of {limit} "
                             f"used); the STEM extension is not possible on this path because {reason}.")
    return result


# ---------------------------------------------------------------------------
# Not filed yet: when to file (filing plan comes from the engine)
# ---------------------------------------------------------------------------

def planned_job_start(profile):
    """The job start to compare against: the accepted offer, else the earliest competing offer."""
    if profile.get("offer_start_date"):
        return parse_date(profile["offer_start_date"]), profile.get("current_employer") or "the offer"
    offers = [offer for offer in profile.get("competing_offers", []) if offer.get("start_date")]
    if offers:
        first = min(offers, key=lambda offer: offer["start_date"])
        return parse_date(first["start_date"]), f"{first['employer']} (earliest offer)"
    return None, None


def scenario_filing_date(profile, status, rule_book, which):
    """File on the earliest or the latest allowed day; show the normal processing ESTIMATE that follows."""
    result = new_result("file_now" if which == "earliest" else "file_at_window_close")
    plan = status.get("filing_plan")
    if profile["application_status"] != "not_filed":
        return cannot_evaluate(result, ["an application that is not filed yet (this one is already filed)"])
    if not plan["available"]:
        return cannot_evaluate(result, [f"an allowed filing date ({plan['message']})"])
    option = plan[which]
    estimate = option["estimate"]
    if not estimate["available"]:
        return cannot_evaluate(result, missing_estimate_items(estimate))

    filing_date = option["filing_date"]
    approval_estimate = estimate["estimated_approval_date"]
    result["events"] = common_opt_events(profile, status)
    result["events"].append(make_event(filing_date, "I-765 filed (in this scenario)",
                                       WARNING if which == "latest" else OK,
                                       f"Filing date is {option['reason']}.", kind="filed"))
    result["events"].append(normal_estimate_event(estimate))
    result["key_figures"]["filing_date"] = filing_date
    result["key_figures"]["estimated_approval_date"] = approval_estimate

    opt_start = status["opt"]["start_date"]
    if opt_start and approval_estimate > opt_start:
        result["notes"].append(f"The approval ESTIMATE ({approval_estimate}) is after the planned OPT start "
                               f"({opt_start}). The card starts on the later of the two, so the OPT dates move "
                               f"with the approval date. Confirm with your DSO.")

    job_start, job_label = planned_job_start(profile)
    if job_start:
        result["events"].append(offer_start_event(job_start, approval_estimate, "Normal processing ESTIMATE"))
        timing = approval_timing(status, job_start, filing_date, approval_estimate, "normal processing ESTIMATE",
                                 estimate.get("percentile"))
        if approval_estimate > job_start:
            result["notes"].append(CARD_MAILING_NOTE)
        gap = calendar_days_between(job_start, approval_estimate)
        relation = (f"{gap} calendar days after" if gap > 0 else
                    "on" if gap == 0 else f"{-gap} calendar days before")
        result["key_figures"]["days_vs_offer_start"] = gap
        result["key_figures"]["days_vs_offer_start_date"] = "normal processing ESTIMATE"
        result["key_figures"]["compared_job_start"] = job_start
        apply_timing(result, timing)
        result["summary"] = (f"Filing {filing_date} points to a normal processing ESTIMATE around "
                             f"{approval_estimate}, {relation} the {job_start} job start at {job_label}."
                             + timing_sentence(timing))
    else:
        result["summary"] = (f"Filing {filing_date} points to a normal processing ESTIMATE around "
                             f"{approval_estimate}. No job start date was entered to compare it with.")

    other = plan["latest" if which == "earliest" else "earliest"]
    shift = calendar_days_between(other["filing_date"], filing_date)
    if shift:
        result["notes"].append(f"The other filing date in this comparison is {other['filing_date']}; this one "
                               f"is {abs(shift)} calendar days {'later' if shift > 0 else 'earlier'}, and the "
                               f"ESTIMATE moves with it.")
    result["notes"].extend(plan["notes"])
    if estimate.get("percentile") is not None:
        result["notes"].append(f"{estimate['percentile']}% is a percentile: some cases take longer than "
                               f"{estimate['months_estimate']} months.")
    result["costs"] = [filing_fee_already_paid(profile, rule_book, timing="paid when filing")]
    stem_possible = status["stem_extension"]["eligible"] is True
    result["total_authorized_months"], result["months_explanation"] = months_for_path(profile, rule_book, stem_possible)
    return result


SCENARIO_FUNCTIONS = {
    "pay_premium_processing": scenario_pay_premium_processing,
    "negotiate_later_start": scenario_negotiate_later_start,
    "wait_and_risk_offer": scenario_wait_and_risk_offer,
    "premium_plus_short_delay": scenario_premium_plus_short_delay,
    "keep_offer_date_premium_paid": lambda profile, status, rule_book: scenario_pay_premium_processing(
        profile, status, rule_book, "keep_offer_date_premium_paid"),
    "move_start_to_guarantee": lambda profile, status, rule_book: scenario_premium_plus_short_delay(
        profile, status, rule_book, "move_start_to_guarantee"),
    "find_job_within_20_days": scenario_find_job_within_limit,
    "find_job_after_limit": scenario_find_job_after_limit,
    "accept_everify_employer":
        lambda profile, status, rule_book: scenario_accept_employer(profile, status, rule_book, True),
    "accept_non_everify_employer":
        lambda profile, status, rule_book: scenario_accept_employer(profile, status, rule_book, False),
    "file_now": lambda profile, status, rule_book: scenario_filing_date(profile, status, rule_book, "earliest"),
    "file_at_window_close":
        lambda profile, status, rule_book: scenario_filing_date(profile, status, rule_book, "latest"),
}

# Scenarios that accept extra inputs (dates the UI can set). Others take none.
SCENARIOS_WITH_OPTIONS = {
    "take_any_qualifying_employment": scenario_take_any_qualifying_employment,
    "switch_employers_later": scenario_switch_employers_later,
}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def compare_scenarios(profile, scenario_names=None, on_date=None, rules=None, processing_times=None,
                      scenario_options=None):
    """Return a dated timeline for each scenario, in the order given, for side-by-side display."""
    # scenario_options: {scenario_name: {option: value}}, e.g. switch dates set in the UI.
    scenario_options = scenario_options or {}
    rules = rules if rules is not None else load_rules()
    processing_times = processing_times if processing_times is not None else load_processing_times()
    on_date = on_date if on_date is not None else load_demo_check_date()
    scenario_names = scenario_names if scenario_names is not None else profile.get("scenarios_to_test", [])

    status = get_status(profile, on_date, rules, processing_times)
    rule_book = RuleBook(rules)
    results = []
    for scenario_name in scenario_names:
        result = new_result(scenario_name)
        if status["unhandled_case"]:
            result = cannot_evaluate(result, status["unhandled_reasons"])
            result["summary"] = status["message"]
        elif scenario_name in SCENARIOS_WITH_OPTIONS:
            result = SCENARIOS_WITH_OPTIONS[scenario_name](profile, status, rule_book,
                                                           scenario_options.get(scenario_name))
        elif scenario_name not in SCENARIO_FUNCTIONS:
            result["evaluable"] = False
            result["summary"] = f"Not built yet: the comparator has no '{scenario_name}' scenario."
        else:
            result = SCENARIO_FUNCTIONS[scenario_name](profile, status, rule_book)
        result["events"].sort(key=lambda event: event["date"])
        results.append(result)

    return {
        "student": profile.get("name"),
        "checked_on": status["checked_on"],
        "disclaimer": status["disclaimer"],
        "scenarios": results,
    }
