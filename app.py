"""
OPT Timeline Simulator: web page (Streamlit).

Start it with:
    streamlit run app.py --browser.gatherUsageStats false

One page, top to bottom:
  1. Who are you?            pick a demo profile, or enter your own situation
                             (custom_profile.py builds the profile), and a check date
  2. Your answer             the answer card (action_plan.py): which options keep
                             the student within the rules and what to do; then
                             where they stand today, with every risk
  3. All options             collapsed "Compare all options": a matrix with options
                             as columns, a timeline bar and outcome for each, then
                             only the figures that differ as rows
  Your dates and details     the engine's dates, unemployment days, STEM
                             eligibility and filing windows (collapsed)

Ground rules this page follows
------------------------------
- All numbers come from engine.py and comparator.py, which read rules.json,
  profiles.json and processing_times.json. This file computes no rule values.
  A student's own answers are turned into a profile by custom_profile.py.
- Every number shows its source (hover the small "?" or read the caption).
  Sources and "needs verification" badges show when the "Show sources and
  verification" toggle is on; the hover tooltips carry them either way.
- It picks an option only when the rules leave exactly one (action_plan.py); otherwise it lists
  the options that keep the student within the rules and picks none. No advice words.
- Local first: calculations read local files only. The one network use is the live rule
  check (live_check.py): two fixed, read-only government queries that send no student data
  and only raise a flag. Its last result is saved to live_check_cache.json; nothing a
  student enters is saved or sent.
"""

import zlib
from datetime import date, datetime

import streamlit as st

from comparator import SCENARIO_TITLES, compare_scenarios
from custom_profile import build_profile, check_answers, what_if_unknowns
from engine import get_status, load_demo_check_date, load_processing_times, load_profiles, load_rules
import live_check
from action_plan import assess, build_plan
from timeline_bar import LEGEND, bar_range, bar_svg, range_size

st.set_page_config(page_title="OPT Timeline Simulator", layout="wide")

# Colors and fonts come from .streamlit/config.toml. CSS only for what the theme
# can't do: tabular figures, the ruled comparison matrix, and two status rules.
PAGE_CSS = """
<style>
.stApp { font-variant-numeric: tabular-nums; }
.st-key-matrix { gap: 0 !important; }
.st-key-mhead { background: #EEF1F5; border-top: 2px solid #1B2433; padding: 0.55rem 0.4rem 0.1rem; }
.st-key-mbar, .st-key-moutcome, .st-key-minputs, [class*="st-key-mrow-"] {
    border-top: 1px solid #D3D8E0; padding: 0.5rem 0.4rem 0.55rem; }
[class*="st-key-mrow-a-"] { background: #F7F8FA; }
.st-key-mdetails { border-top: 2px solid #1B2433; padding: 0.6rem 0.4rem 0; }
[class*="st-key-vsum-"] { border-left: 3px solid #A3161A; padding-left: 0.5rem; }
.st-key-moutcome p { font-size: 0.95rem; }
[class*="st-key-headline-"] [data-testid="stAlertContainer"] { border-left: 5px solid currentColor; }
/* URGENT gets its own orange box; Streamlit's st.warning alone is the WARNING yellow. */
.st-key-headline-urgent [data-testid="stAlertContainer"], [class*="st-key-urgent-"] [data-testid="stAlertContainer"] {
    background-color: #FCEBDD; color: #B9470B; }
.st-key-headline-urgent [data-testid="stAlertContainer"] *, [class*="st-key-urgent-"] [data-testid="stAlertContainer"] * {
    color: #B9470B; }
.st-key-matrix [data-testid="stColumn"] [data-testid="stVerticalBlock"] { gap: 0.2rem; }
.st-key-matrix [data-testid="stCaptionContainer"] { margin-bottom: 0 !important; }
.st-key-matrix [data-testid="stCaptionContainer"] p { margin-bottom: 0; line-height: 1.35; }
svg.opt-bar { display: block; max-width: 100%; }
[class*="st-key-step-"] { gap: 0.1rem; }
[class*="st-key-step-"] [data-testid="stCaptionContainer"] { padding-left: 1.55rem; }
/* Top of page, kept compact so the answer card starts on the first screen. */
.stApp h1 { padding: 0.25rem 0 0.5rem; }
.stApp h2 { padding: 0.75rem 0 0.25rem; }
/* Streamlit pairs a paragraph's 1rem bottom margin with -1rem on its container; zero both together. */
.st-key-sources-row [data-testid="stCaptionContainer"],
.st-key-sources-row [data-testid="stCaptionContainer"] p,
.st-key-privacy-row [data-testid="stCaptionContainer"],
.st-key-privacy-row [data-testid="stCaptionContainer"] p,
.st-key-check-date-note [data-testid="stCaptionContainer"],
.st-key-check-date-note [data-testid="stCaptionContainer"] p,
.st-key-profile-summary [data-testid="stMarkdownContainer"],
.st-key-profile-summary [data-testid="stMarkdownContainer"] p { margin-bottom: 0; }
.st-key-check-date-note { margin-top: -0.6rem; }
.st-key-profile-summary { padding-top: 0.75rem; padding-bottom: 0.75rem; }
.st-key-profile-summary [data-testid="stVerticalBlock"] { gap: 0.15rem; }
.st-key-profile-summary p { line-height: 1.45; }
.st-key-disclaimer-top [data-testid="stAlertContainer"] { padding: 0.55rem 1rem; }
/* Live rule check: a quiet status line, not louder than the answer card. */
.st-key-live-check { gap: 0.4rem; }
.st-key-live-check [data-testid="stAlertContainer"] { padding: 0.45rem 0.9rem; }
.st-key-live-check [data-testid="stAlertContainer"] p { font-size: 0.9rem; }
.st-key-live-check [data-testid="stExpander"] summary { padding-top: 0.35rem; padding-bottom: 0.35rem; }
.st-key-live-check [data-testid="stExpander"] summary p { font-size: 0.875rem; }
/* The answer card is the one bold element: a Docket rule down the left, a Ledger band behind the answer. */
[class*="st-key-answer-one"], [class*="st-key-answer-several"], [class*="st-key-answer-no_decision"] {
    border-left: 4px solid #34418F !important; }
[class*="st-key-answer-none"], [class*="st-key-answer-cannot_work_out"] { border-left: 4px solid #A3161A !important; }
/* The band bleeds to the card's edges: its layout wrapper takes the negative margins (card padding is 15px). */
.st-key-answer-one [data-testid="stLayoutWrapper"]:has(> .st-key-answer-head),
.st-key-answer-several [data-testid="stLayoutWrapper"]:has(> .st-key-answer-head),
.st-key-answer-no_decision [data-testid="stLayoutWrapper"]:has(> .st-key-answer-head) {
    margin: -15px -15px 0.1rem -15px; width: calc(100% + 30px); max-width: none; }
.st-key-answer-one .st-key-answer-head, .st-key-answer-several .st-key-answer-head,
.st-key-answer-no_decision .st-key-answer-head {
    background: #EEF1F5; border-bottom: 1px solid #D3D8E0; padding: 0.85rem 15px 0.75rem; gap: 0.2rem; }
.st-key-answer-head h4 { font-size: 1.7rem; line-height: 1.25; padding: 0; }
.st-key-answer-head [data-testid="stMarkdownContainer"], .st-key-answer-head [data-testid="stCaptionContainer"],
.st-key-answer-head [data-testid="stCaptionContainer"] p { margin-bottom: 0; }
[class*="st-key-answer-label-"] p { font-family: "Iowan Old Style", "Palatino Linotype", Palatino, Charter, Georgia,
    Cambria, "Times New Roman", serif; font-size: 1.1rem; }
.st-key-answer-label-whynot, .st-key-answer-label-cannot { border-top: 1px solid #D3D8E0; padding-top: 0.6rem; }
/* No rule when a group label comes straight after the answer line (e.g. the red card's "Can't be checked"). */
[data-testid="stLayoutWrapper"]:has(> .st-key-answer-head) + [data-testid="stLayoutWrapper"] > [class*="st-key-answer-label-"] {
    border-top: 0; padding-top: 0; }
/* Red card: the alert's icon sized to the larger answer line and centered on it. */
.st-key-answer-head [data-testid="stAlertContainer"] [data-testid="stAlertContentError"] > div > div:has([data-testid="stAlertDynamicIcon"]) {
    align-self: center; }
.st-key-answer-head [data-testid="stAlertDynamicIcon"] { font-size: 1.5rem; line-height: 1; margin-right: 0.6rem; }
.st-key-answer-head [data-testid="stAlertContentError"] [data-testid="stMarkdownContainer"] { width: auto !important; }
/* Own-situation form: fields still to fill in, as a quiet ledger box. */
.stApp .st-key-form-missing { background: #EEF1F5; padding: 0.7rem 1rem 0.8rem; }
.st-key-form-missing ul { margin: 0; padding-left: 1.25rem; }
.st-key-form-missing li { margin: 0; padding: 0; }
.st-key-form-missing [data-testid="stMarkdownContainer"] { margin-bottom: 0; }
</style>
"""
st.html(PAGE_CSS)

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
    """A badge saying whether the given statuses are verified; empty while sources are hidden."""
    if not show_sources:
        return ""
    if any(status not in ("VERIFIED", "PRODUCT DECISION") for status in statuses):
        return ":orange-badge[needs verification]"
    return ":green-badge[verified]"


def number_sources(rule_paths=(), other_source=None):
    """Tooltip text naming where a number comes from (always available on hover)."""
    sources = source_text(rule_paths) if rule_paths else ""
    if other_source:
        sources = (sources + " · " if sources else "") + other_source
    return sources or None


# Who decides each number (shown with every source while sources are on).
RULE_TAG = ":blue-badge[Rule]"      # read from rules.json (a government source) or computed from it
PERSON_TAG = ":gray-badge[Person]"  # entered or decided by a person: profile answers, the processing
                                    # time in processing_times.json, and our product decisions
LIVE_TAG = ":violet-badge[Live]"    # fetched from a government API (live_check.py); never used in a calculation


def is_person_decision(path):
    """rules.json fields that are our product decisions rather than government rules."""
    return path.split(".")[0] == "warning_thresholds" or rule_status(path) == "PRODUCT DECISION"


def source_line(rule_paths=(), other_source=None):
    """The visible 'source: ...' line with its tags and verification badge (shown only when sources are on)."""
    parts = []
    government = [path for path in rule_paths if not is_person_decision(path)]
    decided = [path for path in rule_paths if is_person_decision(path)]
    if government:
        statuses = [rule_status(path) for path in government]
        parts.append(f"{RULE_TAG} {verification_badge(statuses)} source: {safe_markdown(', '.join(government))}")
    if decided:
        parts.append(f"{PERSON_TAG} source: {safe_markdown(', '.join(decided))}")
    if other_source:
        parts.append(f"{PERSON_TAG} source: {safe_markdown(other_source)}")
    return " · ".join(parts)


def source_caption(text):
    """A caption about sources or verification, shown only when sources are on."""
    if show_sources and text:
        st.caption(text)


def show_number(label, value, rule_paths=(), other_source=None):
    """Show one number with its source as a tooltip, and a source caption when sources are on."""
    st.metric(label, str(value), help=number_sources(rule_paths, other_source))
    source_caption(source_line(rule_paths, other_source))


def detail_table(rows):
    """A compact table, one line per figure: label (source on hover) and value.

    rows: (label, value, rule_paths, other_source). With sources on, a third
    column shows each source and its verification badge.
    """
    # Half width while sources are hidden, so each value sits close to its label.
    holder = st.container() if show_sources else st.columns([5, 7])[0]
    with holder, st.container(border=True):
        for label, value, rule_paths, other_source in rows:
            columns = st.columns([3, 2, 5] if show_sources else [3, 2], vertical_alignment="center")
            columns[0].markdown(safe_markdown(label), help=number_sources(rule_paths, other_source))
            columns[1].markdown(f"**{safe_markdown(value)}**")
            if show_sources:
                columns[2].caption(source_line(rule_paths, other_source))


def short_description(profile):
    """The second sentence of the profile's 'demonstrates' text, as a neutral one-line description."""
    sentences = [part.strip() for part in profile.get("demonstrates", "").split(". ") if part.strip()]
    return sentences[1].rstrip(".") if len(sentences) > 1 else profile.get("demonstrates", "")


def show_disclaimer(place):
    """Show the global disclaimer from rules.json (place: "top" or "bottom", for its style hook)."""
    # [rules.json: disclaimers.global]
    with st.container(key=f"disclaimer-{place}"):
        st.info(safe_markdown(rules["disclaimers"]["global"]), icon="ℹ️")


# ---------------------------------------------------------------------------
# Top of page
# ---------------------------------------------------------------------------

st.title("OPT Timeline Simulator")
show_disclaimer("top")
with st.container(horizontal=True, wrap=False, vertical_alignment="center", gap="medium", key="sources-row"):
    show_sources = st.toggle("Show sources and verification", value=False)
    if not show_sources:
        st.caption("Turn this on to see where each number comes from.")
    else:
        st.caption(f"{RULE_TAG} from a government source. {PERSON_TAG} entered or decided by our team or by you. "
                   f"{LIVE_TAG} fetched from a government API just now. No model makes any decision.")


# ---------------------------------------------------------------------------
# Live rule check (live_check.py): flags new publications, never changes a calculation
# ---------------------------------------------------------------------------

def fetch_time_text(fetched_at):
    return datetime.fromisoformat(fetched_at).strftime("%Y-%m-%d %H:%M")


def document_line(document):
    new = " · **new since verification**" if document["new"] else ""
    return (f"- {document['publication_date']} · {safe_markdown(document['type'])} · "
            f"[{safe_markdown(document['title'])}]({document['html_url']}){new}")


def show_rule_check():
    if "live_check" not in st.session_state:  # one fetch per session
        st.session_state["live_check"] = live_check.fetch_all()
    fetched = st.session_state["live_check"]
    verified_on = live_check.review_date(rules)
    verified, total = live_check.verified_count(rules)
    check = live_check.rule_check(verified_on, fetched)
    since = verified_on
    checked = f"{verified} of {total} rules checked by a person so far."
    names = live_check.SOURCES
    label = "Live check" if all(fetched[s]["live"] for s in names) else "Last saved check"
    missing = " or ".join(names[s][0] for s in names if not fetched[s]["ok"])

    if check["state"] == "green":
        st.success(f"{label}: no rule changes published since we verified our rules on {since}. {checked}",
                   icon=":material/check_circle:")
    elif check["state"] == "amber":
        st.warning(f"New rules have been published since we verified ours on {since}. {checked} "
                   f"Confirm with your DSO.", icon=":material/warning:")
    elif check["state"] == "unverified":
        st.info(f"{label}: our rules haven't been verified against official sources yet, so we can't say "
                f"what's new since. {checked} Confirm with your DSO.", icon=":material/info:")
    else:
        st.info(f"Live check incomplete: couldn't reach {missing}, so we can't confirm that nothing was "
                f"published since we verified our rules on {since}. {checked} Confirm with your DSO.", icon=":material/info:")
    if check["proposed_new"]:
        count = len(check["proposed_new"])
        st.caption(f"{count} proposed rule{'s' if count != 1 else ''} published since {verified_on}, "
                   f"not yet in force.")
    for source in live_check.SOURCES:
        result, name = fetched[source], live_check.SOURCES[source][0]
        if not result["live"]:
            last = (f"showing the last check from {fetch_time_text(result['fetched_at'])}"
                    if result["ok"] else "no earlier check is saved")
            st.caption(f"Couldn't reach {name}; {last}.")

    with st.expander(f"What the live check found ({len(check['documents'])} documents)"):
        lines = []
        if check["amendment_date"]:
            new = " · **new since verification**" if check["amendment_new"] else ""
            lines.append(f"- {check['amendment_date']} · 8 CFR 214.2 last amended (eCFR){new}. This section "
                         f"covers every visa category, not only F-1, so an amendment may not change OPT rules.")
        lines += [document_line(document) for document in check["documents"]]
        st.markdown("\n".join(lines) or "Neither source could be reached, and no earlier check is saved.")
        st.caption("Newest five documents from the Department of Homeland Security that mention "
                   "\"optional practical training\". The Federal Register shows what was published, not whether "
                   "a court later blocked it. That's why a person verifies the rules.")
        if show_sources:
            times = [f"{live_check.SOURCES[s][0]} {'fetched' if fetched[s]['live'] else 'saved'} "
                     f"{fetch_time_text(fetched[s]['fetched_at'])}" for s in live_check.SOURCES if fetched[s]["ok"]]
            st.caption(f"{LIVE_TAG} source: {'; '.join(times) or 'no data'}. {PERSON_TAG} verification date: "
                       f"rules.json _last_reviewed ({safe_markdown(rules.get('_last_reviewed'))}).")


with st.container(key="live-check"):
    show_rule_check()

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


F1_ONLY_MESSAGE = ("This tool only covers OPT for F-1 students. For other visa types, speak with an "
                   "immigration advisor.")


def premium_paid_note(check_date):
    """Shown while the tool can't use a premium processing request date: the dates assume a request today."""
    days = rules["premium_processing"]["guarantee_business_days"]["value"]
    st.warning(f"You've already paid for premium processing, but this tool doesn't use your request date yet. "
               f"The dates and fee below assume premium processing is requested today, on {check_date}. Your "
               f"real guarantee date is {days} business days after the date you requested it. Confirm it with "
               f"your DSO.", icon=":material/warning:")


def custom_answers(check_date):
    """The form for a student's own situation. Fields appear only when they apply."""
    # The tool covers F-1 OPT only: anyone else stops here, before the rest of the form.
    visa = st.radio("Are you on an F-1 student visa?", ["Yes", "No"], index=None, horizontal=True, key="c_f1")
    if visa is None:
        st.caption("Answer this first. The rest of the form appears after it.")
        st.stop()
    if visa == "No":
        st.info(F1_ONLY_MESSAGE, icon="ℹ️")
        st.stop()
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
            if answers["premium_processing_paid"]:
                premium_paid_note(check_date)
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
    # Last question on the form, after the facts.
    answers["special_situations"] = st.multiselect(
        "Anything unusual about your case?", rules["rules_not_modeled"]["items"], key="c_special")
    st.caption("These situations involve rules this tool doesn't model. If one applies, we'll point you to "
               "your DSO instead of guessing.")
    return answers


# Each mode keeps its own date: demo students default to demo_check_date (reproducible demos),
# your own situation defaults to the real today. Re-assigning a key keeps it when its widget
# isn't drawn (the other mode is showing), so switching back finds the date where it was left.
for date_key, default_date in (("check_date_demo", demo_check_date), ("check_date_own", date.today())):
    st.session_state[date_key] = st.session_state.get(date_key, default_date)

def clear_my_answers():
    """Reset the custom form: every field keyed c_..., and its date (back to today). Demo settings stay."""
    for key in [key for key in st.session_state if key.startswith("c_")]:
        del st.session_state[key]
    # Deleting a drawn widget's key resets it only on the server: set the ones still on screen, so the
    # browser shows the reset too. Every other field sits behind the F-1 question and comes back at its default.
    st.session_state["c_f1"] = None
    st.session_state["check_date_own"] = date.today()


# One row: whose situation, which student (or the privacy note), and the date.
mode_col, left, right = st.columns([2, 6, 2], gap="medium")
with mode_col:
    mode = st.radio("Whose situation?", ["A demo student", "My own situation"])
with right:
    if mode == "A demo student":
        check_date = st.date_input(
            "Scenario date",
            key="check_date_demo",
            help="Defaults to demo_check_date in profiles.json, so demo results are reproducible.",
        )
        with st.container(key="check-date-note"):
            st.caption("The 'today' in this demo story.")
    else:
        with st.expander("Calculate as of a different date", expanded=False):
            check_date = st.date_input("As of", key="check_date_own",
                                       help="Defaults to today. Change it to plan ahead.")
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
        with st.container(horizontal=True, vertical_alignment="center", gap="medium", key="privacy-row"):
            st.caption("Nothing you enter is saved or sent anywhere. It stays in this browser session.")
            st.button("Clear my answers", icon=":material/restart_alt:", on_click=clear_my_answers)

if mode == "My own situation":
    answers = custom_answers(check_date)
    problems = check_answers(answers)
    if problems:  # one neutral list, so a missing field doesn't look like a WARNING risk
        with st.container(border=True, key="form-missing"):
            st.markdown("\n".join(f"- {safe_markdown(problem)}" for problem in problems))
        st.stop()
    profile = build_profile(answers, check_date)
    profile_source = "your answers (custom_profile.py)"
else:
    profile_source = "profiles.json"


def yes_no_text(value):
    """True / False / None as yes / no / not sure."""
    return {True: "yes", False: "no"}.get(value, "not sure")


with st.container(border=True, key="profile-summary"):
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
    source_caption(f"{PERSON_TAG} source: {profile_source}")

# ---------------------------------------------------------------------------
# Section 2: Where you stand today
# ---------------------------------------------------------------------------

status = get_status(profile, check_date, rules, processing_times)

# Guard: a pending application whose requested OPT period has already passed. The
# engine's dates assume approval by the requested start, so "your OPT ended" would
# be wrong here; nothing past this point can be worked out.
if (not status["unhandled_case"] and profile["application_status"] == "pending"
        and status["opt"]["expiry_date"] and status["opt"]["expiry_date"] < check_date):
    status["unhandled_case"] = True
    status["message"] = (f"Your application is still pending, but the OPT period you requested "
                         f"({status['opt']['start_date']} to {status['opt']['expiry_date']}) has already passed. "
                         f"This tool can't work out what happens next. Please speak with your DSO.")
    status["unhandled_reasons"] = []

# Guard: the grace period after OPT has already ended. Nothing after it is modeled,
# so this is an unhandled case rather than a warning.
grace_end = None if status["unhandled_case"] else status["opt"]["grace_period_end_date"]  # unhandled: no dates
if not status["unhandled_case"] and grace_end and grace_end < check_date:
    status["unhandled_case"] = True
    status["message"] = (f"Your OPT ended on {status['opt']['expiry_date']}, and the grace period ended on "
                         f"{grace_end}. This tool doesn't model what happens after that. Please speak with your DSO.")
    status["unhandled_reasons"] = []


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
        with st.container(key=f"urgent-{zlib.crc32(message.encode())}"):
            st.warning(f":orange-badge[URGENT] {short_message}", icon="🟠")
        if short_message != message:
            with st.popover("Details"):
                st.markdown(message)
    elif risk["level"] == "WARNING":
        st.warning(f":yellow-badge[WARNING] {message}", icon="⚠️")
    else:
        st.info(f":blue-badge[INFO] {message}", icon="ℹ️")


def plural(count, word):
    """'1 day', '20 days'."""
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


STEM_DEADLINE = "STEM extension filing deadline"


def next_deadline(status, stem_designated):
    """The nearest upcoming deadline on or after the check date, as (date, labels), or None.

    Only the wording follows the STEM answer (True, None for not sure, False); the dates are the same.
    """
    windows, opt, unemployment = status["filing_windows"], status["opt"], status["unemployment"]
    deadlines = []
    if not windows["initial_opt"].get("filed_on") and windows["initial_opt"].get("closes_on"):
        deadlines.append((windows["initial_opt"]["closes_on"], "initial OPT filing window closes"))
    if windows["stem_extension"].get("closes_on"):
        deadlines.append((windows["stem_extension"]["closes_on"], STEM_DEADLINE))
    if opt["expiry_date"]:
        deadlines.append((opt["expiry_date"], "OPT end date"))
    if unemployment["limit_reached_on_if_still_unemployed"]:
        deadlines.append((unemployment["limit_reached_on_if_still_unemployed"], "unemployment limit reached"))
    upcoming = [deadline for deadline in deadlines if deadline[0] >= status["checked_on"]]
    if not upcoming:
        return None
    next_date = min(deadline_date for deadline_date, _ in upcoming)
    labels = [label for deadline_date, label in upcoming if deadline_date == next_date]
    if stem_designated is not True and STEM_DEADLINE in labels:
        if "OPT end date" in labels:  # the usual case: the STEM window closes when OPT ends
            labels.remove(STEM_DEADLINE)
            if stem_designated is None:
                labels[labels.index("OPT end date")] = ("OPT end date (also the STEM extension filing deadline, "
                                                        "if your degree qualifies)")
        elif stem_designated is None:
            labels[labels.index(STEM_DEADLINE)] = f"{STEM_DEADLINE}, if your degree qualifies"
    return next_date, " and ".join(labels)


st.header("2. Your answer")
card_spot = st.container()  # filled once the comparisons below have run (they may use dates typed there)

st.subheader("Where you stand today")
if status["unhandled_case"]:
    for reason in status["unhandled_reasons"]:
        st.write(f"- {safe_markdown(reason)}")
else:
    # Risks that bear on a decision stay on the page; INFO-level notes are background.
    decision_risks = [risk for risk in status["risks"] if risk["level"] in ("VIOLATION", "URGENT", "WARNING")]
    background = [risk for risk in status["risks"] if risk not in decision_risks]
    for risk in decision_risks:
        show_risk(risk)
    if background:
        with st.expander(f"Background notes ({len(background)})"):
            for risk in background:
                show_risk(risk)
    source_caption(f"{PERSON_TAG} Warning levels use warning_thresholds in rules.json (product decisions, "
                   f"not government rules).")

# ---------------------------------------------------------------------------
# Section 3: All options (collapsed "Compare all options")
# ---------------------------------------------------------------------------

COMPARE_CAPTION = ("Scenarios appear in the order listed in the profile. The tool picks an option only when the "
                   "rules leave exactly one. Rows show only the figures that differ between options; each "
                   "option's details hold the rest. Hover a figure for its source.")

scenario_names = profile.get("scenarios_to_test", [])


def month_rule_paths(result):
    """The rules.json fields behind a scenario's total authorized months."""
    paths = ["initial_opt.duration_months"]
    if "STEM extension, if" in result["months_explanation"]:
        paths.append("stem_extension.duration_months")
    return paths


UNEMPLOYMENT_LIMIT_PATH = ("stem_extension.total_unemployment_days_limit" if profile["opt_type"] == "stem_extension"
                           else "initial_opt.unemployment_days_limit")
INITIAL_WINDOW_PATHS = ["initial_opt.filing_window_days_before_program_end",
                        "initial_opt.filing_window_days_after_program_end"]
ESTIMATE_SOURCE = "processing_times.json (normal processing ESTIMATE)"
MATRIX_COLUMNS = (1.25, 2)  # label column, then each option column


def offer_comparison_source(result):
    """Where the date compared with the offer start comes from (same split the headline figure used)."""
    compared = result["key_figures"]["days_vs_offer_start_date"]
    if "premium" in compared:
        return ["premium_processing.guarantee_business_days", "federal_holidays"], None
    if "ESTIMATE" in compared or result["scenario"] == "negotiate_later_start":
        return [], ESTIMATE_SOURCE
    return [], profile_source


def cell(text, rule_paths=(), other_source=None, note=None, violation=False):
    """One matrix cell: the figure, its source, an optional note under it, and whether it breaks a limit."""
    return {"text": text, "paths": tuple(rule_paths), "other": other_source, "note": note, "violation": violation}


def cell_filing_date(result):
    filing_date = result["key_figures"]["filing_date"]
    return cell(str(filing_date), INITIAL_WINDOW_PATHS) if filing_date else None


def cell_work_start(result):
    figures = result["key_figures"]
    if figures["work_start_date"] is None:
        return None
    paths, other = offer_comparison_source(result)
    return cell(str(figures["work_start_date"]), paths, other, note=figures["days_vs_offer_start_date"])


def cell_vs_offer(result):
    figures = result["key_figures"]
    days = figures["days_vs_offer_start"]
    if days is None:
        return None
    text = f"{days} days after" if days > 0 else "on the offer start" if days == 0 else f"{-days} days before"
    job_start = figures.get("compared_job_start") or profile.get("offer_start_date")
    paths, other = offer_comparison_source(result)
    return cell(text, paths, other, note=f"vs. job start {job_start}")


def cell_estimate(result):
    estimate = result["key_figures"]["estimated_approval_date"]
    return cell(str(estimate), other_source=ESTIMATE_SOURCE) if estimate else None


def cell_job_start(result, options):
    job_start = result["key_figures"]["job_start_date"]
    if job_start is None:
        return None
    default_start = status["unemployment"]["limit_reached_on_if_still_unemployed"]
    if (result["scenario"] == "take_any_qualifying_employment" and options.get("job_start_date")
            and options["job_start_date"] != str(default_start)):
        return cell(str(job_start), other_source="the date entered above")
    if result["scenario"] in ("find_job_within_20_days", "take_any_qualifying_employment"):
        return cell(str(job_start), [UNEMPLOYMENT_LIMIT_PATH],
                    f"days used from {profile_source}, projected in calendar days",
                    note="latest day the remaining unemployment days allow")
    return cell(str(job_start), other_source=profile_source)


def cell_unemployment(result):
    figures = result["key_figures"]
    used, limit = figures["unemployment_days_used"], figures["unemployment_days_limit"]
    exceeded_on = figures.get("unemployment_limit_exceeded_on")
    if used is None and exceeded_on:
        # No job at all (the offer is lost): the days keep accruing until the limit is passed.
        exceeded = next(event for event in result["events"] if event.get("kind") == "unemployment_limit_exceeded")
        return cell(f"over the limit {exceeded_on}", [UNEMPLOYMENT_LIMIT_PATH],
                    f"requested card start in {profile_source}, projected in calendar days",
                    note=f"if the offer is lost: accruing from the {status['opt']['start_date']} OPT start",
                    violation=exceeded["status"] == "violation")
    if used is None:
        return None
    note = None
    if exceeded_on:  # waiting: the day the limit is passed with no work
        note = (f"over the limit from {exceeded_on}" if used > limit
                else f"if the offer is lost: over the limit from {exceeded_on}")
    return cell(f"{used} of {limit}", [UNEMPLOYMENT_LIMIT_PATH],
                f"days used from {profile_source}, projected in calendar days", note=note, violation=used > limit)


def cell_months(result):
    return cell(str(result["total_authorized_months"]), month_rule_paths(result))


def cost_key(cost):
    return cost["item"], cost["amount_usd"]


def extra_costs(results):
    """The itemized costs that not every option has (the rest are the same for all, and stay in the details)."""
    shared = set.intersection(*[{cost_key(cost) for cost in result["costs"]} for result in results])
    return {result["scenario"]: [cost for cost in result["costs"] if cost_key(cost) not in shared]
            for result in results}


def cell_costs(costs):
    """Differing cost lines, one per line and never summed."""
    if not costs:
        return cell("none")
    lines = [(f"\\${cost['amount_usd']}" if cost["amount_usd"] is not None else "amount missing")
             + f" {safe_markdown(cost['item'])}" for cost in costs]
    sources = " · ".join(f"{cost['source']} ({cost['verification_status']})" for cost in costs)
    return {"text": "  \n".join(lines), "paths": (), "other": sources, "note": costs[0]["timing"],
            "violation": False, "cost_statuses": [cost["verification_status"] or "UNKNOWN" for cost in costs],
            "markdown": True}


def cell_source_line(item):
    """The visible source line for a cell (sources toggle on)."""
    if "cost_statuses" in item:
        tag = RULE_TAG if item["other"].startswith("rules.json") else PERSON_TAG
        return f"{tag} {verification_badge(item['cost_statuses'])} source: {safe_markdown(item['other'])}"
    return source_line(item["paths"], item["other"])


def matrix_row(key, label, label_note=None):
    """One ruled matrix row: a label column and one column per option."""
    holder = st.container(key=key)
    with holder:
        columns = st.columns([MATRIX_COLUMNS[0]] + [MATRIX_COLUMNS[1]] * len(scenario_names), gap="small")
    with columns[0]:
        if label:
            st.markdown(f"**{label}**")
        if label_note:
            st.caption(label_note)
    return columns


def show_cell(item):
    """A matrix cell: value (source on hover), note, and, with sources on, the source line."""
    if item is None:
        st.markdown("–", help="Not worked out in this scenario.")
        return
    text = item["text"] if item.get("markdown") else safe_markdown(item["text"])
    if item["violation"]:
        text = f":red[**✕ {text}**]"
    else:
        text = f"**{text}**"
    st.markdown(text, help=number_sources(item["paths"], item["other"]))
    if item["note"]:
        st.caption(safe_markdown(item["note"]))


def verdict(result, row_keys):
    """The outcome in one short line, from figures the comparator returned (the full sentence is in the details).

    The same compliance check as the answer card (action_plan.assess): an option that
    doesn't comply names its figure; one that can't be checked says so; otherwise
    "Within the rules" plus the first figure that differs between the options.
    """
    figures = result["key_figures"]
    used, limit = figures["unemployment_days_used"], figures["unemployment_days_limit"]
    check = assess(result, profile)
    if check["status"] != "complies":
        return check["short"]
    # The matrix's own rows first; then the other figures, if none of those rows can be described.
    fallback = [key for key in ("vs_offer", "unemployment", "months", "estimate") if key not in row_keys]
    for key in list(row_keys) + fallback:
        if key == "vs_offer" and figures["days_vs_offer_start"] is not None:
            days = figures["days_vs_offer_start"]
            moved = "moved" in figures["days_vs_offer_start_date"]
            if days == 0:
                return "Within the rules · on the offer start"
            if days < 0:
                return f"Within the rules · {plural(-days, 'day')} early"
            return (f"Within the rules · start moved {plural(days, 'day')}" if moved
                    else f"Within the rules · {plural(days, 'day')} late")
        if key == "unemployment" and used is not None:
            return f"Within the rules · {used} of {limit} unemployment days"
        if key == "months" and result["total_authorized_months"] is not None:
            up_to = "up to " if "STEM extension, if" in result["months_explanation"] else ""
            return f"Within the rules · {up_to}{result['total_authorized_months']} months authorized"
        if key in ("estimate", "work_start") and figures["estimated_approval_date"]:
            return f"Within the rules · ESTIMATE {figures['estimated_approval_date']}"
    return "Within the rules"


def show_details(result):
    """Everything about one option that isn't in the matrix: the full outcome, events, months, costs, notes."""
    st.markdown(f"**Outcome:** {safe_markdown(result['summary'])}")
    for item in result["missing_data"]:
        st.caption(f":orange-badge[missing data] {safe_markdown(item)}")
    st.markdown("**Timeline**")
    for event in result["events"]:
        st.markdown(f"{event['date']} {STATUS_BADGES[event['status']]} {safe_markdown(event['label'])}",
                    help=event["detail"] or None)
    show_number("Total authorized months", result["total_authorized_months"], month_rule_paths(result))
    st.caption(safe_markdown(result["months_explanation"]))
    st.markdown("**Costs (itemized)**")
    for cost in result["costs"]:
        amount = f"\\${cost['amount_usd']}" if cost["amount_usd"] is not None else "amount missing"
        badge = verification_badge([cost["verification_status"] or "UNKNOWN"])
        if show_sources:
            badge = (RULE_TAG if cost["source"].startswith("rules.json") else PERSON_TAG) + " " + badge
        st.markdown(f"{amount} · {safe_markdown(cost['item'])} · _{cost['timing']}_ {badge}",
                    help=f"{cost['source']} ({cost['verification_status']})")
    for note in result["notes"]:
        st.caption(safe_markdown(note))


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
st.header("3. All options")
compare_box = st.expander("Compare all options", expanded=False)
with compare_box:
    st.caption(COMPARE_CAPTION)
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

plan_results = []
with compare_box:
    if what_if and scenario_names:
        st.caption("The options below use your answers as entered: a \"not sure\" counts as not confirmed. "
                   "The section above shows each answer.")

    if status["unhandled_case"]:
        st.caption("No comparisons: see the message in section 2.")
    elif scenario_names:
        limit_date = status["unemployment"]["limit_reached_on_if_still_unemployed"]
        st.caption(LEGEND)
        with st.container(key="matrix"):
            # Header: option titles. Then placeholders for the bars and outcomes, filled once results exist.
            head = matrix_row("mhead", "")
            for column, scenario_name in zip(head[1:], scenario_names):
                column.markdown(f"##### {SCENARIO_TITLES.get(scenario_name, scenario_name)}")
            bar_columns = matrix_row("mbar", "Timeline")
            range_spot = bar_columns[0].container()
            bar_spots = [column.container() for column in bar_columns[1:]]
            outcome_columns = matrix_row("moutcome", "Outcome")
            outcome_spots = [column.container() for column in outcome_columns[1:]]

            # Inputs for scenarios that take dates. Values live only in this browser session.
            options_by = {name: {} for name in scenario_names}
            if any(name in ("take_any_qualifying_employment", "switch_employers_later") for name in scenario_names):
                input_columns = matrix_row("minputs", "Your dates")
                for column, scenario_name in zip(input_columns[1:], scenario_names):
                    with column:
                        if scenario_name == "take_any_qualifying_employment":
                            default_start = status["unemployment"]["limit_reached_on_if_still_unemployed"]
                            if default_start:
                                chosen = st.date_input("Job start date", value=default_start, min_value=check_date,
                                                       key=f"{profile['id']}_job_start",
                                                       help="Defaults to the latest day the remaining unemployment "
                                                            "days allow.")
                                options_by[scenario_name] = {"job_start_date": chosen.isoformat()}
                        elif scenario_name == "switch_employers_later":
                            last_day = st.date_input("Last day at the first employer (optional)", value=None,
                                                     key=f"{profile['id']}_last_day")
                            new_start = st.date_input("Start at the E-Verify employer (optional)", value=None,
                                                      key=f"{profile['id']}_new_start")
                            if last_day and new_start:
                                if new_start <= last_day:
                                    st.warning("The new start date has to be after the last day at the first employer.")
                                else:
                                    options_by[scenario_name] = {"last_day_at_first_employer": last_day.isoformat(),
                                                                 "new_employer_start_date": new_start.isoformat()}

            results = [compare_scenarios(profile, [name], check_date, rules, processing_times,
                                         scenario_options={name: options_by[name]})["scenarios"][0]
                       for name in scenario_names]
            plan_results = results

            # Rows: only the figures that differ between options (the full set is in each option's details).
            extras = extra_costs(results)
            candidates = [
                ("filing", "Filing date", None, cell_filing_date),
                ("work_start", "When work can start", None, cell_work_start),
                ("vs_offer", "Compared with the offer start", "calendar days", cell_vs_offer),
                ("estimate", "Normal processing ESTIMATE", None, cell_estimate),
                ("job_start", "Job start", None, lambda result: cell_job_start(result, options_by[result["scenario"]])),
                ("unemployment", "Unemployment days used", "calendar days, of the limit", cell_unemployment),
                ("months", "Total authorized months", None, cell_months),
                ("costs", "Extra cost", "itemized, never summed; shared costs are in the details",
                 lambda result: cell_costs(extras[result["scenario"]])),
            ]
            rows = [(key, label, note, [make(result) for result in results]) for key, label, note, make in candidates]

            def differs(cells):
                return any(cells) and len({item["text"] if item else None for item in cells}) > 1

            visible = [row for row in rows if differs(row[3])] or [row for row in rows if any(row[3])]
            if any(row[0] == "work_start" for row in visible):
                visible = [row for row in visible if row[0] not in ("job_start", "estimate")]  # same dates again
            show_authorization = any(row[0] == "months" for row in visible)

            # Bars: one shared date range, so equal lengths mean equal time across options.
            bar_dates = bar_range(results, profile, limit_date, show_authorization)
            if bar_dates:
                with range_spot:
                    st.caption(f"Scale: {range_size(*bar_dates)}, "
                               f"same for every option here; the scale differs per student.")
                for index, (spot, result) in enumerate(zip(bar_spots, results)):
                    with spot:
                        st.markdown(bar_svg(result, profile, bar_dates, limit_date, show_authorization, uid=index),
                                    unsafe_allow_html=True)

            # Outcome: one line per option; the full sentence is the first thing in its details.
            row_keys = [row[0] for row in visible]
            for index, (spot, result) in enumerate(zip(outcome_spots, results)):
                with spot:
                    line = safe_markdown(verdict(result, row_keys))
                    check = assess(result, profile)
                    missing = (" :orange-badge[missing data]" if result["missing_data"] else "")
                    late_only = check["status"] == "rejected" and not check["short"].startswith("VIOLATION")
                    help_text = check["reason"] if late_only else ("; ".join(result["missing_data"]) or None)
                    if check["status"] == "rejected":
                        with st.container(key=f"vsum-{index}"):
                            st.markdown(f":red[**{line}**]{missing}", help=help_text)
                    else:
                        st.markdown(f"**{line}**{missing}", help=help_text)

            for row_index, (key, label, note, cells) in enumerate(visible):
                columns = matrix_row(f"mrow-{'a' if row_index % 2 else 'b'}-{key}", label, note)
                lines = {cell_source_line(item) for item in cells if item}
                if show_sources and len(lines) == 1:
                    with columns[0]:
                        st.caption(lines.pop())  # one source for the whole row
                    lines = set()
                for column, item in zip(columns[1:], cells):
                    with column:
                        show_cell(item)
                        if show_sources and lines and item:
                            st.caption(cell_source_line(item))

            detail_columns = matrix_row("mdetails", "")
            for column, result in zip(detail_columns[1:], results):
                with column, st.expander("Timeline, costs, notes"):
                    show_details(result)
    else:
        if not_shown:
            st.write("None of the comparisons can be worked out from what you entered. \"Not shown, and why\" "
                     "below names what's missing. The status above still applies.")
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
# The answer card (action_plan.py), drawn into its spot at the top of section 2
# ---------------------------------------------------------------------------

def item_notes(item):
    """An item's caveats, then (sources on) its Rule/Person line, as one small grey caption."""
    notes = [safe_markdown(caveat) for caveat in item.get("caveats", [])]
    line = source_line(item["rule_paths"], item["other_source"])
    if show_sources and line:
        notes.append(line)
    if notes:
        st.caption("  \n".join(notes))


def plan_item(item, number=None, bold=False):
    text = f"**{safe_markdown(item['text'])}**" if bold else safe_markdown(item["text"])
    st.markdown((f"{number}. " if number else "- ") + text)
    item_notes(item)


def show_plan(plan):
    with st.container(border=True, key=f"answer-{plan['verdict']}"):
        answer = f"#### {safe_markdown(plan['answer'])}"
        with st.container(key="answer-head"):  # the answer line and its caveats (a tinted band, see PAGE_CSS)
            if plan["verdict"] in ("none", "cannot_work_out"):
                st.error(answer, icon="🛑")
            else:
                st.markdown(answer)
            if plan["answer_step"]:  # identical outcomes: the answer line is this step; its caveats go under it
                item_notes(plan["answer_step"])
        if plan["alternatives"]:
            for item in plan["alternatives"]:
                plan_item(item)
        if plan["verdict"] == "no_decision":
            upcoming = next_deadline(status, profile.get("stem_designated"))
            st.markdown(f"Your next deadline is {upcoming[0]}: {safe_markdown(upcoming[1])}." if upcoming
                        else "No upcoming deadline can be worked out from the dates entered.")
        if plan["steps"]:
            with st.container(key="answer-label-steps"):
                st.markdown("**What to do**" if plan["verdict"] == "one" or plan["merged"]
                            else "**Under any of these options**")
            for number, item in enumerate(plan["steps"], 1):
                with st.container(key=f"step-{number}"):
                    plan_item(item, number, bold=True)
        if plan["why_not"]:
            with st.container(key="answer-label-whynot"):
                st.markdown("**Why not the others**")
            for item in plan["why_not"]:
                plan_item(item)
        if plan["cannot_check"]:
            with st.container(key="answer-label-cannot"):
                st.markdown("**Can't be checked**")
            if plan["cannot_check_shared"]:  # one reason for every option: a sentence, not a one-item list
                st.markdown(safe_markdown(plan["cannot_check"][0]["text"]))
            else:
                for item in plan["cannot_check"]:
                    plan_item(item)
        if what_if and plan["verdict"] in ("one", "several", "none"):
            st.caption("Based on your answers as entered: a \"not sure\" counts as not confirmed. "
                       "\"Compare all options\" shows what each answer changes.")
        st.markdown(f"**{plan['closing']}**")


with card_spot:
    if profile.get("premium_processing_paid"):
        premium_paid_note(check_date)
    show_plan(build_plan(status, plan_results + not_shown, profile, rules))

# ---------------------------------------------------------------------------
# Your dates and details (collapsed): the rest of the engine's status
# ---------------------------------------------------------------------------

with st.expander("Your dates and details", expanded=False):
    if status["unhandled_case"]:
        st.write("See the message at the top of section 2.")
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
            if opt["expiry_is_expected"]:
                end_row = ("Expected OPT end", opt["expiry_date"], ["initial_opt.duration_months"],
                           f"requested start date in {profile_source}")
            else:
                end_row = ("OPT end (card date)", opt["expiry_date"], [],
                           f"{profile_source} → opt_approved_end_date")
            detail_table([
                ("OPT start", opt["start_date"], [],
                 f"{profile_source} → " + ("opt_requested_start_date" if opt["expiry_is_expected"]
                                           else "opt_approved_start_date")),
                end_row,
                ("Grace period ends", opt["grace_period_end_date"], ["initial_opt.grace_period_days_after_opt_ends"], None),
            ])
        for note in opt["notes"]:
            st.caption(safe_markdown(note))

        estimate = status["normal_processing_estimate"]
        if estimate["applies"]:
            looked_up = processing_times.get("looked_up_date") if processing_times else None
            center_status = estimate.get("verification_status") or "not entered"
            badge = verification_badge([center_status]) if estimate["available"] else ":orange-badge[not entered]"
            st.info(safe_markdown(estimate["message"]), icon="📅")
            source_caption(f"{PERSON_TAG} {badge} source: processing_times.json (looked up {looked_up or 'not recorded'}, "
                           f"by {processing_times.get('looked_up_by') if processing_times else 'n/a'})")

        # --- Unemployment ---
        st.subheader("Unemployment days (calendar days)")
        if unemployment["limit_reached_on_if_still_unemployed"]:
            last_row = ("Limit reached on (if still unemployed)", unemployment["limit_reached_on_if_still_unemployed"],
                        [unemployment_limit_path], None)
        else:
            last_row = ("Clock running", "no", [], None)
        detail_table([
            ("Limit", unemployment["unemployment_days_limit"], [unemployment_limit_path], None),
            ("Used", unemployment["unemployment_days_used"], [],
             f"{profile_source} → unemployment_days_used (as of {unemployment['unemployment_days_as_of']})"),
            ("Remaining", unemployment["unemployment_days_remaining"], [unemployment_limit_path],
             f"minus days used ({profile_source})"),
            last_row,
        ])
        if not unemployment["limit_reached_on_if_still_unemployed"]:
            st.caption("The clock runs only while unemployed during an active OPT period.")
        for note in unemployment["notes"]:
            st.caption(safe_markdown(note))

        # --- STEM extension ---
        st.subheader("STEM extension eligibility")
        stem = status["stem_extension"]
        st.markdown(f"**{safe_markdown(eligibility_text(stem['eligible']))}**",
                    help=source_text(["stem_extension.employer_must_be_everify"]))
        for reason in stem["reasons"]:
            st.write(f"- {safe_markdown(reason)}")
        source_caption(source_line(["stem_extension.employer_must_be_everify"]))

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
            source_caption(source_line(initial_paths))
        with window_cols[1]:
            stem_paths = ["stem_extension.filing_window_days_before_opt_expiry",
                          "stem_extension.filing_deadline_rule"]
            st.markdown("**STEM extension**", help=source_text(stem_paths))
            st.write(safe_markdown(windows["stem_extension"]["summary"]))
            source_caption(source_line(stem_paths))

        if show_sources and status["unverified_rules_used"]:
            # A popover, because Streamlit doesn't allow an expander inside an expander.
            with st.popover(f"Rules used here that are not yet verified ({len(status['unverified_rules_used'])})"):
                for rule in status["unverified_rules_used"]:
                    st.markdown(f":orange-badge[needs verification] {safe_markdown(rule)}")

# ---------------------------------------------------------------------------
# Bottom of page
# ---------------------------------------------------------------------------

st.divider()
with st.expander("What this tool does not model"):
    # [rules.json: rules_not_modeled.items]
    for item in rules["rules_not_modeled"]["items"]:
        st.write(f"- {item}")
    st.caption(safe_markdown(rules["disclaimers"]["unhandled_case"]))
show_disclaimer("bottom")
