"""
The direct answer at the top of the results: which options keep the student within
the rules, and what to do.

build_plan(status, results, profile, rules) reads the engine's status and the
comparator's results and returns a card. It computes nothing new: every date, count
and fee in a step is one the engine or comparator already worked out, and every rule
named is in rules.json.

How options are sorted:
  rejected      the comparator found a violation, or work can start only after the job
                start the option keeps (rules.json employment_rules.may_work_before_ead_approved:
                work can't begin before the EAD is approved, so the student would either
                work before approval or miss the start)
  depends       an application not approved yet, where the option stays within the rules only
                if approval comes inside a window (the comparator's approval timing); listed under
                its own heading with the window, never picked
  cannot check  the comparator couldn't evaluate it, or it names missing data; these are
                never counted and never picked
  complies      everything else (for an application not approved yet: within the rules whatever
                the approval date)

Approval timing (comparator.approval_timing): the card starts on the later of the requested
start and the approval date, and approval can come any day up to the premium guarantee date or
the normal processing ESTIMATE. An option fails when approval can come after the job start it
keeps, since the offer can then start before approval.

The tool picks an option only when the rules leave exactly one. With two or more it
lists them with the figures that differ and picks none; when they lead to the same
dates and figures, it merges them into one answer with the shared steps.
Wording: "keeps you within the rules" and "what to do"; never advice words.
"""

from datetime import date

CLOSING = "Confirm this plan with your DSO before acting."
CLOSING_NO_OPTION = "Contact your DSO as soon as possible."  # when no option keeps the student within the rules
CLOSING_DEPENDS = "Talk to your DSO before accepting an offer."  # nothing safe whatever the timing; some options depend on it
NO_OPTION_VERDICTS = ("none", "cannot_work_out", "violation")
EAD_RULE = "employment_rules.may_work_before_ead_approved"
EARLIEST_START_NOTE = ("The earliest possible start is {date}. Work can begin only once your EAD card has arrived "
                       "and its start date has been reached. Mailing time isn't modeled, so confirm the start "
                       "date with your DSO.")
NUMBER_WORDS = {2: "Two", 3: "Three", 4: "Four"}
TIMING_STATUSES = ("pending", "not_filed")  # applications whose card dates depend on when USCIS acts
# The options that keep the offer date with premium processing: they work if USCIS happens to act early.
PREMIUM_KEEPS_OFFER = ("pay_premium_processing", "keep_offer_date_premium_paid")


def as_date(value):
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def step(text, rule_paths=(), other_source=None, caveats=()):
    """text: the action, one sentence. caveats: conditions and limits, shown smaller under it."""
    return {"text": text, "rule_paths": list(rule_paths), "other_source": other_source, "caveats": list(caveats)}


def rule_value(rules, path):
    entry = rules
    for key in path.split("."):
        entry = entry[key]
    return entry["value"] if isinstance(entry, dict) else entry


def events_of(result, kind):
    return [event for event in result["events"] if event.get("kind") == kind]


def first_event(result, kind):
    found = events_of(result, kind)
    return found[0] if found else None


def unemployment_path(profile):
    return ("stem_extension.total_unemployment_days_limit" if profile.get("opt_type") == "stem_extension"
            else "initial_opt.unemployment_days_limit")


# ---------------------------------------------------------------------------
# Sorting the options
# ---------------------------------------------------------------------------

def starts_after_kept_job_start(result):
    """True when work can start only after the job start this option keeps."""
    figures = result.get("key_figures", {})
    work, job = as_date(figures.get("work_start_date")), as_date(figures.get("job_start_date"))
    return work is not None and job is not None and work > job


def violations(result):
    return [event for event in result["events"] if event.get("status") == "violation"]


def timing_of(result):
    return result.get("key_figures", {}).get("timing")


def sort_options(results, profile):
    groups = {"complies": [], "depends": [], "rejected": [], "cannot_check": []}
    for result in results:
        groups[assess(result, profile)["status"]].append(result)
    return groups["complies"], groups["depends"], groups["rejected"], groups["cannot_check"]


def count_text(low, high, limit):
    return f"{high} of {limit}" if low is None or low == high else f"{low} to {high} of {limit}"


# ---------------------------------------------------------------------------
# Steps for an option that complies (only facts the comparator already has)
# ---------------------------------------------------------------------------

def earliest_start(result, status, profile):
    """The card start date, or the approval date if later, while the card isn't in hand yet.
    None once the card has started on an approved application (the card is already issued)."""
    card_start = as_date(status["opt"].get("start_date"))
    checked_on = as_date(status["checked_on"])
    approval = first_event(result, "approval")
    if profile.get("application_status") == "approved" and (card_start is None or card_start <= checked_on):
        return None
    candidates = [day for day in (card_start, as_date(approval["date"]) if approval else None) if day]
    return max(candidates) if candidates else None


def cost_named(result, word):
    return next((cost for cost in result.get("costs", []) if word in cost["item"]), None)


def money(cost):
    return f"${cost['amount_usd']}" if cost and cost.get("amount_usd") is not None else "amount missing"


def filing_step(result):
    filed = [event for event in events_of(result, "filed") if "(in this scenario)" in event["label"]]
    if not filed:
        return None
    fee = cost_named(result, "I-765")
    approval = first_event(result, "approval")
    text = f"File the I-765 on {filed[0]['date']} ({money(fee)})." if fee else f"File the I-765 on {filed[0]['date']}."
    caveats = [f"The normal processing ESTIMATE that follows is {approval['date']}."] if approval else []
    timing = timing_of(result)
    if approval and timing and timing.get("percentile") is not None:
        caveats = [f"The normal processing ESTIMATE that follows is {approval['date']}; {timing['percentile']}% of "
                   f"cases are completed by then, so a slower case would move the job start."]
    return step(text, [fee["source"].removeprefix("rules.json: ")] if fee else [],
                "processing_times.json (normal processing ESTIMATE)" if approval else None, caveats)


def premium_step(result, rules):
    requested = first_event(result, "premium_requested")
    approval = first_event(result, "approval")
    fee = cost_named(result, "Premium processing")
    if not (requested and approval and fee):
        return None
    days = rule_value(rules, "premium_processing.guarantee_business_days")
    guarantee = approval["date"]
    if fee["timing"] == "already paid":  # requested before: state the guarantee date, nothing to buy
        caveats = [f"It counts {days} business days from your request on {requested['date']}.",
                   f"{guarantee} is when USCIS must act. If it asks for more evidence instead of approving, the "
                   f"start date has to move again."]
        today = first_event(result, "today")
        if today and as_date(guarantee) < as_date(today["date"]):
            caveats.append("That date has passed. If USCIS hasn't acted on your case, contact USCIS and your DSO.")
        return step(f"Your premium processing guarantee date is {guarantee}.",
                    ["premium_processing.guarantee_business_days"],
                    "your answers (date you requested premium processing)", caveats)
    form = fee["item"].split("(")[-1].rstrip(")") if "(" in fee["item"] else fee["item"]
    return step(f"Request premium processing ({form}, {money(fee)}); the guarantee date is {guarantee}.",
                ["fees.premium_processing_i907", "premium_processing.guarantee_business_days"],
                "the request date assumed in this comparison (the check date)",
                [f"The guarantee date counts {days} business days from a request on {requested['date']}; a later "
                 f"request moves it.",
                 f"{guarantee} is when USCIS must act. If it asks for more evidence instead of approving, the start "
                 f"date has to move again."])


def job_step(result, status, profile, rules):
    job = first_event(result, "job_start")
    if not job:
        return None
    name = result["scenario"]
    paths, source, caveats = [], "your answers (job start date)", []
    if name in ("find_job_within_20_days", "take_any_qualifying_employment"):
        hours = rule_value(rules, "employment_rules.minimum_hours_per_week_to_count_as_employed")
        text = f"Start a qualifying job by {job['date']}."
        caveats = [f"It counts only at {hours} or more hours per week and when related to your degree."]
        paths = ["employment_rules.minimum_hours_per_week_to_count_as_employed",
                 "employment_rules.employment_must_relate_to_degree", unemployment_path(profile)]
        source = "your answers (unemployment days used)"
    else:
        original = first_event(result, "original_job_start")
        employer = profile.get("current_employer") or "your employer"
        if job["label"].startswith("Job start at "):
            employer = job["label"].removeprefix("Job start at ").split(" (")[0]
        if original:
            text = f"Ask {employer} to start on or after {job['date']} instead of {original['date']}."
            paths = ["premium_processing.guarantee_business_days"] if first_event(result, "premium_requested") else []
        else:
            text = f"Start at {employer} on {job['date']}."
    timing = timing_of(result)
    if timing:  # not approved yet: the card start depends on when USCIS acts
        word = "planned" if profile.get("application_status") == "not_filed" else "requested"
        span = (f"on {timing['card_from']}" if timing["card_from"] == timing["card_to"]
                else f"between {timing['card_from']} and {timing['card_to']}")
        caveats.append(f"Your card starts on the later of your {word} start ({timing['requested_start']}) and the "
                       f"approval date, so {span}. Work can begin only once your EAD card has arrived and its "
                       f"start date has been reached. Mailing time isn't modeled, so confirm the start date with "
                       f"your DSO.")
        paths.append(EAD_RULE)
        return step(text, paths, source, caveats)
    earliest = earliest_start(result, status, profile)
    if earliest:
        caveats.append(EARLIEST_START_NOTE.format(date=earliest))
        paths.append(EAD_RULE)
    return step(text, paths, source, caveats)


def unemployment_step(result, profile):
    figures = result.get("key_figures", {})
    used, limit = figures.get("unemployment_days_used"), figures.get("unemployment_days_limit")
    # The count runs to the day work can start: the later of the approval date and the job start.
    dates = [as_date(figures.get(key)) for key in ("work_start_date", "job_start_date")]
    through = max((day for day in dates if day is not None), default=None)
    if used is None or limit is None or through is None:
        return None
    low = figures.get("unemployment_days_min")
    if low is not None and low != used:
        return step(f"Unemployment days through {through}: {low} to {used} of {limit}, depending on the approval "
                    f"date.", [unemployment_path(profile)], "your answers (OPT start and unemployment days used)")
    return step(f"Unemployment days through {through}: {used} of {limit}.", [unemployment_path(profile)],
                "your answers (OPT start and unemployment days used)")


def stem_step(result, rules):
    opens, deadline = first_event(result, "stem_window_opens"), first_event(result, "stem_deadline")
    fee = cost_named(result, "STEM")
    if not (opens and deadline):
        return None
    form = rule_value(rules, "stem_extension.requires_training_plan_form")
    return step(f"File the STEM extension ({money(fee)}) between {opens['date']} and {deadline['date']}.",
                ["stem_extension.filing_window_days_before_opt_expiry", "stem_extension.filing_deadline_rule",
                 "stem_extension.requires_training_plan_form", "stem_extension.employer_must_be_everify",
                 "fees.i765_stem_extension"], None,
                [f"It needs training plan form {form}, and the employer must be enrolled in E-Verify."])


def steps_for(result, status, profile, rules):
    built = [filing_step(result), premium_step(result, rules), job_step(result, status, profile, rules),
             unemployment_step(result, profile), stem_step(result, rules)]
    return [item for item in built if item]


# ---------------------------------------------------------------------------
# Lines for options that don't comply, or can't be checked
# ---------------------------------------------------------------------------

def why_not(result, profile):
    """The card's line for an option that doesn't comply: its title and assess()'s reason."""
    verdict = assess(result, profile)
    return step(f"{result['title']}: {verdict['reason']}", verdict["rule_paths"])


def assess(result, profile):
    """The one compliance check the card and the matrix share.

    Returns {status, reason, short, rule_paths}: status is complies, rejected or cannot_check;
    reason is the card's sentence (None when it complies); short is a few words for the matrix."""
    timing = timing_of(result)
    if result.get("evaluable", True) and timing and timing["result"] in ("fails_late", "fails_limit"):
        return assess_timing(result, timing, profile)  # fails on timing alone, whatever data is still missing
    if not result.get("evaluable", True) or result.get("missing_data"):
        return {"status": "cannot_check", "reason": cannot_check_line(result)["text"].split(": ", 1)[1],
                "short": "Can't be checked", "rule_paths": []}
    if timing and not [event for event in violations(result) if event.get("kind") != "unemployment_limit_exceeded"]:
        return assess_timing(result, timing, profile)
    if not violations(result) and not starts_after_kept_job_start(result):
        return {"status": "complies", "reason": None, "short": "Within the rules", "rule_paths": []}
    figures = result.get("key_figures", {})
    used, limit = figures.get("unemployment_days_used"), figures.get("unemployment_days_limit")
    work = figures.get("work_start_date")
    job = figures.get("job_start_date")
    broken = violations(result)
    if broken:
        paths = [unemployment_path(profile)]
        if figures.get("unemployment_limit_exceeded_on"):
            text = (f"passes the {limit}-day unemployment limit on {figures['unemployment_limit_exceeded_on']}, "
                    f"before work can start ({work}).")
            short = f"VIOLATION: over limit {figures['unemployment_limit_exceeded_on']}"
        elif used is not None and limit is not None and used > limit and (work or job):
            text = f"{used} unemployment days by the {work or job} start, over the {limit}-day limit."
            short = f"VIOLATION: {used} unemployment days"
        elif used is not None and limit is not None and used > limit:
            text = f"passes the {limit}-day unemployment limit on {broken[0]['date']}."
            short = f"VIOLATION: over limit {broken[0]['date']}"
        else:
            first = min(broken, key=lambda event: event["date"])
            text, paths = f"{first['label']} on {first['date']}.", []
            short = f"VIOLATION: {first['label'][0].upper() + first['label'][1:].lower()}"
        return {"status": "rejected", "reason": text, "short": short, "rule_paths": paths}
    gap = (as_date(work) - as_date(job)).days
    days = f"{gap} calendar day{'s' if gap != 1 else ''}"
    return {"status": "rejected",
            "reason": f"the {figures.get('days_vs_offer_start_date') or 'approval date'} ({work}) is {days} after "
                      f"the {job} job start it keeps, and work can't begin before the EAD is approved.",
            "short": f"Not within the rules: {gap} day{'s' if gap != 1 else ''} late", "rule_paths": [EAD_RULE]}


def assess_timing(result, timing, profile):
    """assess() for an application not approved yet: decided by when approval can come."""
    limit = timing["limit"]
    if timing["result"] == "safe":
        return {"status": "complies", "reason": None, "short": "Within the rules", "rule_paths": []}
    if timing["result"] == "depends":
        return {"status": "depends",
                "reason": f"within the rules only if USCIS approves between {timing['window_from']} and "
                          f"{timing['window_to']}.",
                "short": f"Depends: approval {timing['window_from']} to {timing['window_to']}",
                "rule_paths": [unemployment_path(profile), EAD_RULE]}
    if timing["result"] == "fails_limit":
        low = timing["unemployment_min"]
        return {"status": "rejected",
                "reason": f"{low} unemployment days by the {timing['job_start']} start even if approval comes on "
                          f"{timing['approval_by']}, over the {limit}-day limit.",
                "short": f"VIOLATION: {low} unemployment days", "rule_paths": [unemployment_path(profile)]}
    late = timing["days_late"]
    days = f"{late} calendar day{'s' if late != 1 else ''}"
    reason = (f"approval can come as late as the {timing['approval_label']} ({timing['approval_by']}), {days} "
              f"after the {timing['job_start']} job start it keeps, and work can't begin before approval.")
    if result["scenario"] in PREMIUM_KEEPS_OFFER:
        reason += f" It works only if USCIS acts by {timing['job_start']}, before its deadline."
    return {"status": "rejected", "reason": reason,
            "short": f"Not within the rules: up to {late} day{'s' if late != 1 else ''} late",
            "rule_paths": [EAD_RULE]}


def added_fees(result):
    """The fees this option adds itself (not ones already paid)."""
    extras = [cost for cost in result.get("costs", []) if cost.get("timing") == "added by this scenario"]
    if not extras:
        return "no extra fees"
    return " and ".join(f"an extra {money(cost)} {COST_PHRASES.get(cost['source'], 'for the ' + cost['item'])}"
                        for cost in extras)


def depends_line(result, profile):
    """The card's line for an option that is within the rules only inside an approval window."""
    timing = timing_of(result)
    verdict = assess(result, profile)
    caveats = [f"An earlier approval starts the card sooner, and more than {timing['limit']} unemployment days "
               f"pass before {timing['job_start']} (up to {timing['unemployment_max']})."]
    later = f"If approval comes after {timing['window_to']}, the job start would have to move again"
    if timing.get("percentile") is not None:
        later += f"; {timing['percentile']}% of cases are completed by that ESTIMATE"
    caveats.append(later + ".")
    return step(f"{result['title']} ({timing['job_start']}, {added_fees(result)}): {verdict['reason']}",
                verdict["rule_paths"], None, caveats)


def cannot_check_line(result):
    if not result.get("evaluable", True):  # the comparator lists what it needs
        reason = "; ".join(result.get("missing_data") or []) or result.get("summary", "")
        return step(f"{result['title']}: needs {reason}.")
    missing = "; ".join(result["missing_data"])  # evaluable, but a missing item leaves part undated
    return step(f"{result['title']}: {missing[:1].upper() + missing[1:]}.")


def cannot_check_lines(results):
    """One line per option; when every option has the same reason, that reason once, as one sentence."""
    lines = [cannot_check_line(result) for result in results]
    reasons = {line["text"].split(": ", 1)[1] for line in lines}
    if len(lines) < 2 or len(reasons) != 1:
        return lines
    reason = reasons.pop()
    options = "Both options" if len(lines) == 2 else f"All {NUMBER_WORDS.get(len(lines), str(len(lines))).lower()} options"
    if reason.startswith("needs "):
        return [step(f"{options} need {reason.removeprefix('needs ')}")]
    return [step(f"{options}: {reason}")]


# ---------------------------------------------------------------------------
# Comparing options that all comply
# ---------------------------------------------------------------------------

COST_PHRASES = {  # how a fee reads in "an extra $N ...", by its rules.json entry
    "rules.json: fees.i765_stem_extension": "filing for the STEM extension",
    "rules.json: fees.premium_processing_i907": "for premium processing",
}


def cost_signature(cost):
    return cost["source"], cost.get("amount_usd")


def extra_fees(result, complying):
    """Only the fees this option adds that not every complying option has (fees all share, such as
    the I-765 already paid, are left out)."""
    shared = set.intersection(*({cost_signature(cost) for cost in other.get("costs", [])} for other in complying))
    extras = [cost for cost in result.get("costs", [])
              if cost_signature(cost) not in shared and cost.get("timing") != "already paid"]
    if not extras:
        return "no extra fees"
    return " and ".join(f"an extra {money(cost)} {COST_PHRASES.get(cost['source'], 'for the ' + cost['item'])}"
                        for cost in extras)


def figures_of(result, complying):
    figures = result.get("key_figures", {})
    return {
        "fees": extra_fees(result, complying),
        "months": f"{result.get('total_authorized_months')} authorized months",
        "start": f"job start {figures.get('job_start_date')}",
        "unemployment": f"{count_text(figures.get('unemployment_days_min'), figures.get('unemployment_days_used'), figures.get('unemployment_days_limit'))} "
                        f"unemployment days",
    }


def compare(complying):
    per_option = [figures_of(result, complying) for result in complying]
    differing = [key for key in per_option[0] if len({figures[key] for figures in per_option}) > 1]
    lines = [step(f"{result['title']}: {', '.join(figures[key] for key in differing)}")
             for result, figures in zip(complying, per_option)]
    return differing, lines


def shared_steps(step_lists):
    first, rest = step_lists[0], step_lists[1:]
    return [item for item in first if all(any(other["text"] == item["text"] for other in steps) for steps in rest)]


# ---------------------------------------------------------------------------
# The card
# ---------------------------------------------------------------------------

def violation_reason(risk):
    """One plain clause for a VIOLATION the engine found today, from the figures it already reports."""
    facts = risk.get("facts", {})
    if risk.get("kind") == "filed_outside_window":
        return ("your application was filed before the filing window opened" if facts.get("filed_early")
                else "your application was filed after the filing window closed")
    if risk.get("kind") == "unemployment_over_limit":
        return f"you have used {facts['used']} unemployment days, over the {facts['limit']}-day limit"
    if risk.get("kind") == "requested_start_out_of_range":
        return (f"your requested OPT start date is too early (it must be {facts['allowed_from']})"
                if facts.get("too_early")
                else f"your requested OPT start date is more than {facts['latest_days']} days after your "
                     f"program end date")
    if risk.get("kind") == "working_before_approval":
        return "you are working before your OPT is approved"
    if risk.get("kind") == "filing_window_closed":
        return f"the filing window closed on {facts['closes_on']} and no filing date is recorded"
    message = risk["message"].rstrip(".")
    return message[:1].lower() + message[1:]


def build_plan(status, results, profile, rules):
    """Return the answer card as a dict (see the module docstring)."""
    plan = {"verdict": None, "answer": "", "answer_step": None, "picked": None, "steps": [], "alternatives": [],
            "merged": [],
            "depends": [], "why_not": [], "cannot_check": [], "cannot_check_shared": False, "closing": CLOSING}
    if status.get("unhandled_case"):
        message = status.get("message") or "This situation is outside what the tool models."
        # The engine's messages usually end by pointing to the DSO already; don't say it twice.
        answer = message if "DSO" in message else f"{message} Speak with your DSO."
        plan.update(verdict="cannot_work_out", answer=answer, closing=CLOSING_NO_OPTION)
        return plan
    # A rule is already broken today: say so first, and show no steps that assume an approval.
    violations = [risk for risk in status.get("risks", []) if risk.get("level") == "VIOLATION"]
    if violations:
        lead = "Your situation already breaks a rule" if len(violations) == 1 else \
            f"Your situation already breaks {len(violations)} rules"
        plan.update(verdict="violation", closing=CLOSING_NO_OPTION,
                    answer=f"{lead}: {'; '.join(violation_reason(risk) for risk in violations)}.")
        return plan
    if not results:
        plan.update(verdict="no_decision",
                    answer="Nothing to decide from what you entered: none of the comparisons in this tool apply "
                           "to this situation.")
        return plan

    complies, depends, rejected, cannot_check = sort_options(results, profile)
    plan["depends"] = [depends_line(result, profile) for result in depends]
    plan["why_not"] = [why_not(result, profile) for result in rejected]
    # Not approved yet: an option picked or listed is within the rules whatever the approval date.
    whatever = " whatever the approval date" if profile.get("application_status") in TIMING_STATUSES else ""
    plan["cannot_check"] = cannot_check_lines(cannot_check)
    plan["cannot_check_shared"] = len(cannot_check) > 1 and len(plan["cannot_check"]) == 1  # one reason for all

    if len(complies) == 1:
        chosen = complies[0]
        plan.update(verdict="one", picked=chosen["scenario"],
                    answer=f"One option keeps you within the rules{whatever}: {chosen['title']}.",
                    steps=steps_for(chosen, status, profile, rules))
    elif len(complies) > 1:
        differing, lines = compare(complies)
        steps = shared_steps([steps_for(result, status, profile, rules) for result in complies])
        if differing:
            plan.update(verdict="several", alternatives=lines, steps=steps,
                        answer=f"These options keep you within the rules{whatever}: "
                               f"{'; '.join(result['title'] for result in complies)}.")
        else:
            # Same outcome either way: one answer, led by the first shared action, with no mention of options.
            answer_step = None
            if steps:
                answer_step, steps = steps[0], steps[1:]  # the answer line is this step; its caveats go under it
                first = answer_step["text"]
                answer = f"To stay within the rules, {first[0].lower() + first[1:].rstrip('.')}."
            else:
                count = NUMBER_WORDS.get(len(complies), str(len(complies)))
                answer = f"{count} options keep you within the rules, with the same dates and figures."
            plan.update(verdict="several", steps=steps, merged=[result["title"] for result in complies],
                        answer=answer, answer_step=answer_step)
    elif depends:  # nothing is safe whatever the timing, but some options work inside a window
        plan.update(verdict="depends", closing=CLOSING_DEPENDS,
                    answer="No option keeps you within the rules whatever the approval date. The options below "
                           "depend on when USCIS acts.")
    elif rejected:  # every option breaks a rule (a violation found today is handled above)
        plan.update(verdict="none",
                    answer="None of the options we model keeps you within the rules. Speak with your DSO now.")
    else:
        plan.update(verdict="cannot_work_out",
                    answer="None of the options can be checked from what you entered. \"Can't be checked\" "
                           "names what's missing.")
    if plan["verdict"] in NO_OPTION_VERDICTS:
        plan["closing"] = CLOSING_NO_OPTION
    return plan
