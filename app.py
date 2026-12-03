"""
OPT Timeline Simulator: web page (Streamlit).

Start it with:
    streamlit run app.py --browser.gatherUsageStats false

One page, three sections, top to bottom:
  1. Who are you?            pick a demo profile, or enter your own situation
                             (custom_profile.py builds the profile), and a check date
  2. Where you stand today   the engine's status and risks (collapsed; VIOLATION
                             and URGENT risks always shown above it)
  3. Your options            each scenario side by side, in profile order

Ground rules this page follows
------------------------------
- All numbers come from engine.py and comparator.py, which read rules.json,
  profiles.json and processing_times.json. This file computes no rule values.
  A student's own answers are turned into a profile by custom_profile.py.
- Every number shows its source (hover the small "?" or read the caption).
  Anything not VERIFIED gets a visible "needs verification" badge.
- It describes outcomes only: no ranking, no picking, no advice words.
- Offline: it reads local files only. Nothing is saved or written to disk.
"""

import streamlit as st

from comparator import SCENARIO_TITLES, compare_scenarios
from custom_profile import build_profile, check_answers, what_if_unknowns
from engine import get_status, load_demo_check_date, load_processing_times, load_profiles, load_rules

st.set_page_config(page_title="OPT Timeline Simulator", layout="wide")

# ---------------------------------------------------------------------------
# Load the local data files (read only)
# ---------------------------------------------------------------------------

rules = load_rules()
profiles = load_profiles()
processing_times = load_processing_times()
demo_check_date = load_demo_check_date()

STATUS_BADGES = {  # comparator event status -> colored badge (built-in Markdown directive)
    "ok": ":green-badge[ok]",
    "warning": ":orange-badge[warning]",
    "violation": ":red-badge[violation]",
}


# ---------------------------------------------------------------------------
# Small display helpers
# ---------------------------------------------------------------------------

def safe_markdown(text):
    """Escape characters Streamlit Markdown would misread ($ starts math, [ ] start directives)."""
    return str(text).replace("$", "\\$").replace("[", "\\[").replace("]", "\\]")


def rule_status(path):
    """Return the verification status of a rules.json entry, given a dotted path."""
    entry = rules
    for key in path.split("."):
        entry = entry[key]
    if isinstance(entry, dict):
        return entry.get("verification_status", "UNKNOWN")
    return "PRODUCT DECISION"


def source_text(paths):
    """One line naming each rules.json field used and its verification status (for tooltips)."""
    return " · ".join(f"rules.json → {path} ({rule_status(path)})" for path in paths)


def verification_badge(statuses):
    """A visible badge if any of the given statuses is not VERIFIED, else an empty string."""
    if any(status not in ("VERIFIED", "PRODUCT DECISION") for status in statuses):
        return ":orange-badge[needs verification]"
    return ":green-badge[verified]"


def show_number(label, value, rule_paths=(), other_source=None):
    """Show one number with its source as a tooltip and a small caption with a verification badge."""
    sources = source_text(rule_paths) if rule_paths else ""
    if other_source:
        sources = (sources + " · " if sources else "") + other_source
    st.metric(label, str(value), help=sources or None)
    statuses = [rule_status(path) for path in rule_paths]
    if statuses:
        st.caption(f"{verification_badge(statuses)} source: {safe_markdown(', '.join(rule_paths))}")
    elif other_source:
        st.caption(f"source: {safe_markdown(other_source)}")


def short_description(profile):
    """The second sentence of the profile's 'demonstrates' text, as a neutral one-line description."""
    sentences = [part.strip() for part in profile.get("demonstrates", "").split(". ") if part.strip()]
    return sentences[1].rstrip(".") if len(sentences) > 1 else profile.get("demonstrates", "")


def show_disclaimer():
    """Show the global disclaimer from rules.json."""
    # [rules.json: disclaimers.global]
    st.info(safe_markdown(rules["disclaimers"]["global"]), icon="ℹ️")


# ---------------------------------------------------------------------------
# Top of page
# ---------------------------------------------------------------------------

st.title("OPT Timeline Simulator")
show_disclaimer()

# ---------------------------------------------------------------------------
# Section 1: Who are you?
# ---------------------------------------------------------------------------

st.header("1. Who are you?")

YES_NO_UNSURE = {"Yes": True, "No": False, "Not sure": None}
APPLICATION_LABELS = {"not_filed": "Not filed yet", "pending": "Filed, waiting for a decision",
                      "approved": "Approved (I have the card)"}
EMPLOYMENT_LABELS = {"unemployed": "Searching for work", "offer_accepted": "Accepted an offer, not started yet",
                     "employed": "Working now", "deciding": "Choosing between offers",
                     "self_employed": "Self-employed or volunteering"}
OPT_TYPE_LABELS = {"initial": "Initial (post-completion) OPT", "stem_extension": "STEM extension",
                   "pre_completion": "Pre-completion OPT"}


def yes_no_unsure(label, key, help_text=None):
    """A Yes / No / Not sure choice, returned as True / False / None."""
    choice = st.radio(label, list(YES_NO_UNSURE), index=2, horizontal=True, key=key, help=help_text)
    return YES_NO_UNSURE[choice]


def custom_answers(check_date):
    """The form for a student's own situation. Fields appear only when they apply."""
    answers = {}
    degree_col, application_col, employment_col = st.columns(3, border=True)

    with degree_col:
        st.markdown("**Degree**")
        answers["name"] = st.text_input("Name (optional, shown on this page only)", key="c_name")
        answers["degree_level"] = st.selectbox("Degree level", ["bachelors", "masters", "doctorate"],
                                               format_func=str.title, key="c_level")
        answers["major"] = st.text_input("Major", key="c_major")
        answers["stem_designated"] = yes_no_unsure(
            "STEM-designated degree?", "c_stem",
            "The CIP code on your I-20 decides this. Your DSO can confirm it.")
        answers["program_end_date"] = st.date_input("Program end date", value=None, key="c_program_end")

    with application_col:
        st.markdown("**OPT application**")
        answers["opt_type"] = st.selectbox("OPT type", list(OPT_TYPE_LABELS), format_func=OPT_TYPE_LABELS.get,
                                           key="c_opt_type",
                                           help="Choose STEM extension only if your extension application "
                                                "is already filed. To plan one, enter your initial OPT.")
        status = st.radio("Application status", list(APPLICATION_LABELS), format_func=APPLICATION_LABELS.get,
                          key="c_app_status")
        answers["application_status"] = status
        if status in ("pending", "approved"):
            answers["application_filed_date"] = st.date_input("Date filed", value=None, key="c_filed")
        how = st.radio("Filed online or on paper?" if status != "not_filed" else "Will you file online or on paper?",
                       ["Online", "Paper"], horizontal=True, key="c_online")
        answers["filed_online"] = how == "Online"
        if status in ("not_filed", "pending"):
            answers["opt_requested_start_date"] = st.date_input(
                "Requested OPT start date" if status == "pending" else "OPT start date you plan to request",
                value=None, key="c_requested_start",
                help="Optional. Without it, the expected OPT end date can't be worked out.")
            centers = list((processing_times or {}).get("service_centers", {}))
            answers["service_center"] = st.selectbox("Service center", centers, key="c_center",
                                                     help="Choices come from processing_times.json.")
        if status == "pending":
            answers["premium_processing_paid"] = st.checkbox("Already paid for premium processing",
                                                             key="c_premium")
        if status == "approved":
            answers["opt_approved_start_date"] = st.date_input("Card start date", value=None, key="c_card_start")
            answers["opt_approved_end_date"] = st.date_input("Card end date", value=None, key="c_card_end")
        answers["dso_recommendation_date"] = st.date_input("DSO recommendation date (optional)", value=None,
                                                           key="c_dso")

    with employment_col:
        st.markdown("**Employment**")
        employment = st.radio("Employment status", list(EMPLOYMENT_LABELS), format_func=EMPLOYMENT_LABELS.get,
                              key="c_employment")
        answers["employment_status"] = employment
        if employment in ("offer_accepted", "employed"):
            answers["current_employer"] = st.text_input("Employer", key="c_employer")
            answers["employer_everify"] = yes_no_unsure("Employer enrolled in E-Verify?", "c_everify")
            answers["offer_start_date"] = st.date_input(
                "Job start date" if employment == "offer_accepted" else "Job start date (optional)",
                value=None, key="c_offer_start")
        if employment == "unemployed" and status == "approved":
            answers["last_employment_end_date"] = st.date_input("Last job ended (optional)", value=None,
                                                                key="c_last_job")
        if employment == "deciding":
            offer_count = st.number_input("Number of offers", min_value=1, max_value=4, value=2, key="c_offer_count")
            answers["competing_offers"] = []
            for index in range(int(offer_count)):
                st.caption(f"Offer {index + 1}")
                answers["competing_offers"].append({
                    "employer": st.text_input("Employer", key=f"c_offer_{index}_name"),
                    "everify": yes_no_unsure("E-Verify?", f"c_offer_{index}_everify"),
                    "start_date": st.date_input("Start date", value=None, key=f"c_offer_{index}_start"),
                })
        # Unemployment days only count during an active OPT period.
        card_start = answers.get("opt_approved_start_date")
        if status == "approved" and card_start and card_start <= check_date:
            answers["unemployment_days_used"] = st.number_input("Unemployment days used so far", min_value=0,
                                                                value=0, key="c_days_used")
            answers["unemployment_days_as_of"] = st.date_input("Counted as of", value=check_date,
                                                               key="c_days_as_of")

    # [rules.json: rules_not_modeled.items]  The engine reads these from special_situations.
    answers["special_situations"] = st.multiselect(
        "Do any of these apply to you?", rules["rules_not_modeled"]["items"], key="c_special",
        help="The tool doesn't model these. Choosing one shows the 'speak with your DSO' message.")
    return answers


mode = st.radio("Whose situation?", ["A demo student", "My own situation"], horizontal=True)
left, right = st.columns([2, 1])
with right:
    check_date = st.date_input(
        "Check date",
        value=demo_check_date,
        help="Defaults to demo_check_date in profiles.json, so demo results are reproducible.",
    )
with left:
    if mode == "A demo student":
        # Arjun (profile id early_start_date) is selected by default.
        default_index = next((i for i, p in enumerate(profiles) if p["id"] == "early_start_date"), 0)
        profile = st.selectbox(
            "Student profile",
            profiles,
            index=default_index,
            format_func=lambda p: f"{p['name']}: {short_description(p)}",
        )
    else:
        st.caption("Nothing you enter is saved or sent anywhere. It stays in this browser session.")

if mode == "My own situation":
    answers = custom_answers(check_date)
    problems = check_answers(answers)
    if problems:
        for problem in problems:
            st.warning(problem)
        st.stop()
    profile = build_profile(answers, check_date)
    profile_source = "your answers (custom_profile.py)"
else:
    profile_source = "profiles.json"


def yes_no_text(value):
    """True / False / None as yes / no / not sure."""
    return {True: "yes", False: "no"}.get(value, "not sure")


with st.container(border=True):
    degree_col, application_col, employment_col = st.columns(3)
    with degree_col:
        st.markdown("**Degree**")
        st.write(f"{profile['degree_level'].title()}, {profile['major']}")
        st.write("STEM-designated degree: " + yes_no_text(profile.get("stem_designated")))
        st.write(f"Program end date: {profile['program_end_date']}")
    with application_col:
        st.markdown("**OPT application**")
        st.write(f"Status: {APPLICATION_LABELS.get(profile['application_status'], profile['application_status'])}")
        if profile["application_status"] != "not_filed":
            st.write(f"Filed: {profile.get('application_filed_date') or 'not recorded'}")
        if profile.get("opt_approved_start_date"):
            st.write(f"Card dates: {profile['opt_approved_start_date']} to {profile['opt_approved_end_date']}")
        else:
            st.write(f"Requested start: {profile.get('opt_requested_start_date') or 'not entered'}")
    with employment_col:
        st.markdown("**Employment**")
        st.write(f"Status: {EMPLOYMENT_LABELS.get(profile['employment_status'], profile['employment_status'])}")
        if profile.get("current_employer"):
            st.write(f"Employer: {profile['current_employer']} "
                     f"(E-Verify: {yes_no_text(profile.get('employer_everify'))})")
        if profile.get("offer_start_date"):
            st.write(f"Offer start: {profile['offer_start_date']}")
        if profile.get("last_employment_end_date"):
            st.write(f"Last job ended: {profile['last_employment_end_date']}")
        for offer in profile.get("competing_offers", []):
            st.write(f"Offer: {offer['employer']} (E-Verify: {yes_no_text(offer.get('everify'))}), "
                     f"starts {offer['start_date'] or 'not entered'}")
    st.caption(f"source: {profile_source}")

# ---------------------------------------------------------------------------
# Section 2: Where you stand today
# ---------------------------------------------------------------------------

status = get_status(profile, check_date, rules, processing_times)


def one_line(message, minimum_characters=40):
    """Return the opening sentence(s) of a message, adding sentences until it's long enough to say something."""
    sentences = message.split(". ")
    short = sentences[0]
    for sentence in sentences[1:]:
        if len(short) >= minimum_characters:
            break
        short += ". " + sentence
    return short if short.endswith(".") or short == message else short + "."


def show_risk(risk):
    """Show one risk as a colored callout: red violation, orange urgent, yellow warning, blue info."""
    message = safe_markdown(risk["message"])
    if risk["level"] == "VIOLATION":
        st.error(f":red-badge[VIOLATION] {message}", icon="🛑")
    elif risk["level"] == "URGENT":
        # One line on the page; the full text sits behind a "Details" popover.
        short_message = one_line(message)
        st.warning(f":orange-badge[URGENT] {short_message}", icon="🟠")
        if short_message != message:
            with st.popover("Details"):
                st.markdown(message)
    elif risk["level"] == "WARNING":
        st.warning(f":yellow-badge[WARNING] {message}", icon="⚠️")
    else:
        st.info(f":blue-badge[INFO] {message}", icon="ℹ️")


# VIOLATION and URGENT items, and unhandled cases, stay visible outside the collapsed panel.
if status["unhandled_case"]:
    st.error(safe_markdown(status["message"]), icon="🛑")
    for reason in status["unhandled_reasons"]:
        st.write(f"- {safe_markdown(reason)}")
else:
    for risk in status["risks"]:
        if risk["level"] in ("VIOLATION", "URGENT"):
            show_risk(risk)

with st.expander("Where you stand today", expanded=False):
    if status["unhandled_case"]:
        st.write("See the message above.")
    else:
        opt = status["opt"]
        unemployment = status["unemployment"]
        unemployment_limit_path = ("stem_extension.total_unemployment_days_limit"
                                   if profile["opt_type"] == "stem_extension"
                                   else "initial_opt.unemployment_days_limit")

        # --- OPT dates ---
        st.subheader("OPT dates")
        st.caption(f"Phase on {check_date}: **{opt['phase']}**")
        if opt["start_date"] is not None:
            date_cols = st.columns(3)
            with date_cols[0]:
                show_number("OPT start", opt["start_date"],
                            other_source=f"{profile_source} → " + ("opt_requested_start_date" if opt["expiry_is_expected"]
                                                               else "opt_approved_start_date"))
            with date_cols[1]:
                if opt["expiry_is_expected"]:
                    show_number("Expected OPT end", opt["expiry_date"], ["initial_opt.duration_months"],
                                other_source=f"requested start date in {profile_source}")
                else:
                    show_number("OPT end (card date)", opt["expiry_date"],
                                other_source=f"{profile_source} → opt_approved_end_date")
            with date_cols[2]:
                show_number("Grace period ends", opt["grace_period_end_date"],
                            ["initial_opt.grace_period_days_after_opt_ends"])
        for note in opt["notes"]:
            st.caption(safe_markdown(note))

        estimate = status["normal_processing_estimate"]
        if estimate["applies"]:
            looked_up = processing_times.get("looked_up_date") if processing_times else None
            center_status = estimate.get("verification_status") or "not entered"
            badge = verification_badge([center_status]) if estimate["available"] else ":orange-badge[not entered]"
            st.info(safe_markdown(estimate["message"]), icon="📅")
            st.caption(f"{badge} source: processing_times.json (looked up {looked_up or 'not recorded'}, "
                       f"by {processing_times.get('looked_up_by') if processing_times else 'n/a'})")

        # --- Unemployment ---
        st.subheader("Unemployment days (calendar days)")
        unemployment_cols = st.columns(4)
        with unemployment_cols[0]:
            show_number("Limit", unemployment["unemployment_days_limit"], [unemployment_limit_path])
        with unemployment_cols[1]:
            show_number("Used", unemployment["unemployment_days_used"],
                        other_source=f"{profile_source} → unemployment_days_used "
                                     f"(as of {unemployment['unemployment_days_as_of']})")
        with unemployment_cols[2]:
            show_number("Remaining", unemployment["unemployment_days_remaining"], [unemployment_limit_path],
                        other_source=f"minus days used ({profile_source})")
        with unemployment_cols[3]:
            if unemployment["limit_reached_on_if_still_unemployed"]:
                show_number("Limit reached on (if still unemployed)",
                            unemployment["limit_reached_on_if_still_unemployed"], [unemployment_limit_path])
            else:
                st.metric("Clock running", "no")
                st.caption("The clock runs only while unemployed during an active OPT period.")
        for note in unemployment["notes"]:
            st.caption(safe_markdown(note))

        # --- STEM extension ---
        st.subheader("STEM extension eligibility")
        stem = status["stem_extension"]
        eligible_text = {True: "Eligible", False: "Not eligible"}.get(stem["eligible"], str(stem["eligible"]).capitalize())
        st.markdown(f"**{safe_markdown(eligible_text)}**",
                    help=source_text(["stem_extension.employer_must_be_everify"]))
        for reason in stem["reasons"]:
            st.write(f"- {safe_markdown(reason)}")
        st.caption(f"{verification_badge([rule_status('stem_extension.employer_must_be_everify')])} "
                   f"source: stem_extension.employer_must_be_everify")

        # --- Filing windows ---
        st.subheader("Filing windows")
        windows = status["filing_windows"]
        window_cols = st.columns(2)
        with window_cols[0]:
            initial_paths = ["initial_opt.filing_window_days_before_program_end",
                             "initial_opt.filing_window_days_after_program_end"]
            st.markdown("**Initial OPT**", help=source_text(initial_paths))
            st.write(safe_markdown(windows["initial_opt"]["summary"]))
            if windows["initial_opt"].get("filing_note"):
                st.write(safe_markdown(windows["initial_opt"]["filing_note"]))
            plan = status.get("filing_plan")
            if plan:
                st.write(safe_markdown(plan["message"]))
                for option in (plan["earliest"], plan["latest"]):
                    if option and option["estimate"]["available"]:
                        st.write(f"- If filed {option['filing_date']}: normal processing ESTIMATE around "
                                 f"{option['estimate']['estimated_approval_date']}")
                for note in plan["notes"]:
                    st.caption(safe_markdown(note))
            st.caption(f"{verification_badge([rule_status(p) for p in initial_paths])} "
                       f"source: {', '.join(initial_paths)}")
        with window_cols[1]:
            stem_paths = ["stem_extension.filing_window_days_before_opt_expiry",
                          "stem_extension.filing_deadline_rule"]
            st.markdown("**STEM extension**", help=source_text(stem_paths))
            st.write(safe_markdown(windows["stem_extension"]["summary"]))
            st.caption(f"{verification_badge([rule_status(p) for p in stem_paths])} source: {', '.join(stem_paths)}")

        # --- Risks ---
        st.subheader("Risks")
        risks = status["risks"]
        serious = [risk for risk in risks if risk["level"] in ("VIOLATION", "URGENT", "WARNING")]
        if not serious:
            # Next upcoming deadline: the earliest of these dates on or after the check date.
            deadlines = []
            if not windows["initial_opt"].get("filed_on") and windows["initial_opt"].get("closes_on"):
                deadlines.append((windows["initial_opt"]["closes_on"], "initial OPT filing window closes"))
            if windows["stem_extension"].get("closes_on"):
                deadlines.append((windows["stem_extension"]["closes_on"], "STEM extension filing deadline"))
            if opt["expiry_date"]:
                deadlines.append((opt["expiry_date"], "OPT end date"))
            if unemployment["limit_reached_on_if_still_unemployed"]:
                deadlines.append((unemployment["limit_reached_on_if_still_unemployed"], "unemployment limit reached"))
            upcoming = [d for d in deadlines if d[0] >= check_date]
            next_text = ""
            if upcoming:
                next_date = min(d[0] for d in upcoming)
                labels = " and ".join(label for deadline_date, label in upcoming if deadline_date == next_date)
                next_text = f" Next deadline: {next_date} ({labels})."
            st.success(f"On track: no violations, urgent items, or warnings on {check_date}.{next_text}", icon="✅")
        if any(risk["level"] in ("VIOLATION", "URGENT") for risk in risks):
            st.caption("VIOLATION and URGENT items are shown above this panel so they are never hidden.")
        for risk in risks:
            if risk["level"] in ("WARNING", "INFO"):
                show_risk(risk)
        st.caption("Warning levels use warning_thresholds in rules.json (product decisions, not government rules).")

        if status["unverified_rules_used"]:
            # A popover, because Streamlit doesn't allow an expander inside an expander.
            with st.popover(f"Rules used here that are not yet verified ({len(status['unverified_rules_used'])})"):
                for rule in status["unverified_rules_used"]:
                    st.markdown(f":orange-badge[needs verification] {safe_markdown(rule)}")

# ---------------------------------------------------------------------------
# Section 3: Your options, side by side
# ---------------------------------------------------------------------------

st.header("3. Your options, side by side")
st.caption("Scenarios appear in the order listed in the profile. Each one describes an outcome; "
           "none is ranked. Hover an event for how its date was worked out.")

scenario_names = profile.get("scenarios_to_test", [])


def headline_kind(results):
    """Pick the headline figure for this profile: the first key figure its scenarios actually have."""
    # Order: days relative to the offer start (Arjun), unemployment days (Sofia), months (Daniel).
    figures = [result["key_figures"] for result in results if result["evaluable"]]
    if figures and all(f["days_vs_offer_start"] is not None for f in figures):
        return "days_vs_offer_start"
    if figures and all(f["estimated_approval_date"] is not None for f in figures):
        return "estimated_approval"  # filing-date scenarios with no job start to compare
    if figures and all(f["unemployment_days_used"] is not None for f in figures):
        return "unemployment_days"
    return "months"


def month_rule_paths(result):
    """The rules.json fields behind a scenario's total authorized months."""
    paths = ["initial_opt.duration_months"]
    if "STEM extension, if" in result["months_explanation"]:
        paths.append("stem_extension.duration_months")
    return paths


def show_headline(kind, result):
    """Show the one figure that differs between scenarios, with its source."""
    if not result["evaluable"]:
        st.metric("Headline", "n/a")
        return
    figures = result["key_figures"]
    if kind == "days_vs_offer_start":
        days = figures["days_vs_offer_start"]
        value = (f"{days} days after" if days > 0 else
                 "on the offer start" if days == 0 else f"{-days} days before")
        compared = figures["days_vs_offer_start_date"]
        job_start = figures.get("compared_job_start") or profile.get("offer_start_date")
        label = f"vs. job start ({job_start})"  # short, so it isn't cut off
        st.caption(f"Compares: {safe_markdown(compared)}")
        if "premium" in compared:
            show_number(label, value, ["premium_processing.guarantee_business_days", "federal_holidays"])
        elif "ESTIMATE" in compared or result["scenario"] == "negotiate_later_start":
            show_number(label, value, other_source="processing_times.json (normal processing ESTIMATE)")
        else:
            show_number(label, value, other_source=profile_source)
    elif kind == "estimated_approval":
        st.caption(f"Filed {figures['filing_date']}")
        show_number("Normal processing ESTIMATE", figures["estimated_approval_date"],
                    other_source="processing_times.json (normal processing ESTIMATE)")
    elif kind == "unemployment_days":
        limit_path = ("stem_extension.total_unemployment_days_limit" if profile["opt_type"] == "stem_extension"
                      else "initial_opt.unemployment_days_limit")
        show_number("Unemployment days used",
                    f"{figures['unemployment_days_used']} of {figures['unemployment_days_limit']}",
                    [limit_path], other_source=f"days used from {profile_source}, projected in calendar days")
    else:
        show_number("Total authorized months", result["total_authorized_months"], month_rule_paths(result))


def eligibility_text(eligible):
    """STEM eligibility value as a short phrase."""
    return {True: "Eligible", False: "Not eligible"}.get(eligible, str(eligible).capitalize())


def show_what_if(comparisons):
    """Each 'not sure' answer, run once with yes and once with no, side by side."""
    st.subheader("What your \"not sure\" answers change")
    st.caption("Each question below is run through the same engine and comparator twice, once answered yes "
               "and once answered no. Your other answers stay as entered.")
    month_paths = ["initial_opt.duration_months", "stem_extension.duration_months",
                   "stem_extension.employer_must_be_everify"]
    for comparison in comparisons:
        st.markdown(f"**{safe_markdown(comparison['question'])}**")
        sides = comparison["sides"]
        summaries = [{(r["title"], r["summary"]) for r in side["scenarios"]} for side in sides]
        same_everywhere = set.intersection(*summaries) if summaries else set()
        for column, side in zip(st.columns(len(sides), border=True), sides):
            with column:
                st.markdown(f"**If {side['answer'].lower()}**")
                show_number("Total authorized months", side["total_authorized_months"], month_paths)
                st.caption(safe_markdown(side["months_explanation"]))
                st.write(f"STEM extension: {safe_markdown(eligibility_text(side['stem_eligible']))}")
                for result in side["scenarios"]:
                    if (result["title"], result["summary"]) not in same_everywhere:
                        st.markdown(f"- {safe_markdown(result['title'])}: {safe_markdown(result['summary'])}")


what_if = ([] if status["unhandled_case"] or mode != "My own situation"
           else what_if_unknowns(profile, check_date, rules, processing_times))
if what_if:
    show_what_if(what_if)

# Which picked scenarios can run is the comparator's call: it marks the rest
# "can't be evaluated" and names the missing data. Nothing is re-checked here.
first_pass = ([] if status["unhandled_case"] or not scenario_names
              else compare_scenarios(profile, scenario_names, check_date, rules, processing_times)["scenarios"])
not_shown = [result for result in first_pass if not result["evaluable"]]
scenario_names = [result["scenario"] for result in first_pass if result["evaluable"]]
runs_under_some_answer = {result["scenario"] for comparison in what_if for side in comparison["sides"]
                          for result in side["scenarios"]}

if what_if and scenario_names:
    st.caption("The cards below use your answers as entered: a \"not sure\" counts as not confirmed. "
               "The section above shows each answer.")

if status["unhandled_case"]:
    st.error(safe_markdown(status["message"]), icon="🛑")
elif scenario_names:
    columns = st.columns(len(scenario_names), border=True)

    # Pass 1: title, a placeholder for the headline, date inputs, then the result.
    cards = []
    for column, scenario_name in zip(columns, scenario_names):
        with column:
            st.subheader(SCENARIO_TITLES.get(scenario_name, scenario_name))
            headline_spot = st.container()  # filled in pass 2, directly under the title

            # Inputs for scenarios that take dates. Values live only in this browser session.
            options = {}
            if scenario_name == "take_any_qualifying_employment":
                default_start = status["unemployment"]["limit_reached_on_if_still_unemployed"]
                if default_start:
                    chosen = st.date_input("Job start date", value=default_start, min_value=check_date,
                                           key=f"{profile['id']}_job_start",
                                           help="Defaults to the latest day the remaining unemployment days allow.")
                    options = {"job_start_date": chosen.isoformat()}
            elif scenario_name == "switch_employers_later":
                last_day = st.date_input("Last day at the first employer (optional)", value=None,
                                         key=f"{profile['id']}_last_day")
                new_start = st.date_input("Start at the E-Verify employer (optional)", value=None,
                                          key=f"{profile['id']}_new_start")
                if last_day and new_start:
                    if new_start <= last_day:
                        st.warning("The new start date has to be after the last day at the first employer.")
                    else:
                        options = {"last_day_at_first_employer": last_day.isoformat(),
                                   "new_employer_start_date": new_start.isoformat()}

            result = compare_scenarios(profile, [scenario_name], check_date, rules, processing_times,
                                       scenario_options={scenario_name: options})["scenarios"][0]
            cards.append((column, headline_spot, result))

    # The headline figure is chosen once for the whole profile, so all cards show the same kind.
    kind = headline_kind([result for _, _, result in cards])

    # Pass 2: headline, summary, timeline, months, costs.
    for column, headline_spot, result in cards:
        with headline_spot:
            show_headline(kind, result)
        with column:
            # One-line summary (red box only when the outcome contains a violation).
            has_violation = any(event["status"] == "violation" for event in result["events"])
            if not result["evaluable"]:
                st.warning(safe_markdown(result["summary"]))
                continue
            if has_violation:
                st.error(safe_markdown(result["summary"]))
            else:
                st.markdown(f"**{safe_markdown(result['summary'])}**")
            for item in result["missing_data"]:
                st.caption(f":orange-badge[missing data] {safe_markdown(item)}")

            # Dated events, in order.
            st.markdown("**Timeline**")
            for event in result["events"]:
                st.markdown(f"`{event['date']}` {STATUS_BADGES[event['status']]} {safe_markdown(event['label'])}",
                            help=event["detail"] or None)

            # Total authorized months.
            show_number("Total authorized months", result["total_authorized_months"], month_rule_paths(result))
            st.caption(safe_markdown(result["months_explanation"]))

            # Itemized costs (never summed).
            st.markdown("**Costs (itemized)**")
            for cost in result["costs"]:
                amount = f"\\${cost['amount_usd']}" if cost["amount_usd"] is not None else "amount missing"
                badge = verification_badge([cost["verification_status"] or "UNKNOWN"])
                st.markdown(f"{amount} · {safe_markdown(cost['item'])} · _{cost['timing']}_ {badge}",
                            help=f"{cost['source']} ({cost['verification_status']})")

            for note in result["notes"]:
                st.caption(safe_markdown(note))
else:
    st.write("None of the comparison scenarios in this tool match this situation. The status above still applies.")

if not_shown:
    with st.expander(f"Not shown, and why ({len(not_shown)})"):
        for result in not_shown:
            reason = "; ".join(result["missing_data"]) or result["summary"]
            st.markdown(f"**{safe_markdown(result['title'])}**: needs {safe_markdown(reason)}")
            if result["scenario"] in runs_under_some_answer:
                st.caption("Runs under one of your \"not sure\" answers: see the section above.")

# ---------------------------------------------------------------------------
# Bottom of page
# ---------------------------------------------------------------------------

st.divider()
with st.expander("What this tool does not model"):
    # [rules.json: rules_not_modeled.items]
    for item in rules["rules_not_modeled"]["items"]:
        st.write(f"- {item}")
    st.caption(safe_markdown(rules["disclaimers"]["unhandled_case"]))
show_disclaimer()
