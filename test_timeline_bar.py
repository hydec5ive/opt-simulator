"""
Checks for the timeline bars (timeline_bar.py). Run it with:  python test_timeline_bar.py

  A. Every event the comparator returns has a kind (the bars find dates by kind, never by label).
  B. Arjun: one shared range; no stretch is red (no option breaks the unemployment limit once
     the card starts on the later of the requested start and approval); hatched amber where work
     only starts after the offer start; the later start shows where its approval window opens.
  C. Sofia: the stretch after the limit is red and runs to the bar's end; the bars
     within the limit have none.
  D. Daniel: months differ, so the end of authorized work is drawn and the range
     covers it; no stretch, since no outcome overshoots.
  E. Each bar is one SVG with an aria-label that names its range.
  F. A job start moved under 5 days is one marker ("job (+2 days)"); a longer move keeps both.
     When OPT ends past the scale, the bar shows an arrow and the real end date.
None of the checks modifies any file.
"""

from comparator import compare_scenarios
from engine import get_status, load_demo_check_date, load_processing_times, load_profiles, load_rules
from timeline_bar import bar_range, bar_svg, marker_dates, stretch

CHECK_DATE = load_demo_check_date()
RULES, TIMES = load_rules(), load_processing_times()
PROFILES = {profile["id"]: profile for profile in load_profiles()}
RESULTS = []


def report(title, lines, passed):
    print("=" * 78)
    print(f"CHECK {title}")
    for line in lines:
        print(f"   {line}")
    print(f"   {'PASS' if passed else 'FAIL'}\n")
    RESULTS.append(passed)


def run(profile_id):
    profile = PROFILES[profile_id]
    status = get_status(profile, CHECK_DATE, RULES, TIMES)
    results = compare_scenarios(profile, None, CHECK_DATE, RULES, TIMES)["scenarios"]
    return profile, status["unemployment"]["limit_reached_on_if_still_unemployed"], results


def describe(result, profile, limit_date):
    shaded = stretch(result, profile, limit_date)
    if not shaded:
        return None
    return ("red" if shaded[2] else "amber", str(shaded[0]), str(shaded[1]) if shaded[1] else "bar end")


def check_kinds():
    missing = [(profile_id, event["label"]) for profile_id in PROFILES for result in run(profile_id)[2]
               for event in result["events"] if event.get("kind", "other") == "other"]
    report("A: every event has a kind", [f"Events without a kind: {missing or 'none'}"], not missing)


def check_arjun():
    profile, limit_date, results = run("early_start_date")
    shades = {result["scenario"]: describe(result, profile, limit_date) for result in results}
    lines = [f"Range: {bar_range(results, profile, limit_date, False)}"] + [f"{k}: {v}" for k, v in shades.items()]
    by_name = {result["scenario"]: result for result in results}
    window = [marker for marker in marker_dates(by_name["negotiate_later_start"], profile, False)
              if marker[1] == "window"]
    lines.append(f"Later start window marker: {[(str(m[0]), m[2]) for m in window]}")
    passed = (all(shade and shade[0] == "amber" for shade in shades.values())
              and [str(marker[0]) for marker in window] == ["2027-02-09"])
    report("B: Arjun's stretches", lines, passed)


def check_sofia():
    profile, limit_date, results = run("unemployment_clock")
    shades = {result["scenario"]: describe(result, profile, limit_date) for result in results}
    passed = (shades["find_job_after_limit"] == ("red", "2026-12-22", "bar end")
              and shades["find_job_within_20_days"] is None and shades["take_any_qualifying_employment"] is None)
    report("C: Sofia's stretches", [f"{k}: {v}" for k, v in shades.items()], passed)


def check_daniel():
    profile, limit_date, results = run("everify_choice")
    start, end = bar_range(results, profile, limit_date, True)
    svgs = [bar_svg(result, profile, (start, end), limit_date, True, index) for index, result in enumerate(results)]
    passed = (end.year >= 2030 and all("End of authorized work" in svg for svg in svgs)
              and all(describe(result, profile, limit_date) is None for result in results))
    report("D: Daniel's authorized time", [f"Range: {start} to {end}"], passed)


def check_svg():
    lines, passed = [], True
    for profile_id in PROFILES:
        profile, limit_date, results = run(profile_id)
        dates = bar_range(results, profile, limit_date, False)
        if dates is None:  # no option can be evaluated (e.g. already over the limit): the page draws no bars
            lines.append(f"{profile['name']}: no bars (no option can be evaluated)")
            continue
        for index, result in enumerate(results):
            svg = bar_svg(result, profile, dates, limit_date, False, index)
            ok = svg.count("<svg") == 1 and f"{dates[0]} to {dates[1]}" in svg and 'role="img"' in svg
            passed &= ok
        lines.append(f"{profile['name']}: {len(results)} bars, range {dates[0]} to {dates[1]}")
    report("E: one labeled SVG per bar", lines, passed)


def check_merge_and_end():
    profile, limit_date, results = run("early_start_date")
    by_name = {result["scenario"]: result for result in results}
    short = [marker[2] for marker in marker_dates(by_name["premium_plus_short_delay"], profile, False)]
    long_move = [marker[2] for marker in marker_dates(by_name["negotiate_later_start"], profile, False)]
    dates = bar_range(results, profile, limit_date, False)
    premium_svg = bar_svg(by_name["pay_premium_processing"], profile, dates, limit_date, False, 0)
    lines = [f"Short move markers: {short}", f"Long move markers: {long_move}",
             f"Premium bar names the OPT end past the scale: {'Expected OPT end 2028-01-04 ›' in premium_svg}"]
    passed = ("original" not in short and "job (+2 days)" in short and "original" in long_move
              and "job" in long_move and "Expected OPT end 2028-01-04 ›" in premium_svg)
    report("F: merged marker; OPT end past the scale", lines, passed)


def check_new_demo_students():
    _, amara_limit, amara = run("over_unemployment_limit")
    tomas_profile, tomas_limit, tomas = run("not_filed_yet")
    amara_range = bar_range(amara, PROFILES["over_unemployment_limit"], amara_limit, False)
    tomas_range = bar_range(tomas, tomas_profile, tomas_limit, False)
    svgs = [bar_svg(result, tomas_profile, tomas_range, tomas_limit, False, i) for i, result in enumerate(tomas)]
    lines = [f"Amara range: {amara_range} (no bars drawn)", f"Tomas range: {tomas_range}, {len(svgs)} bars"]
    passed = amara_range is None and tomas_range is not None and len(svgs) == 2 and all('role="img"' in s for s in svgs)
    report("G: added students (Amara no bars, Tomas two)", lines, passed)


if __name__ == "__main__":
    check_kinds()
    check_arjun()
    check_sofia()
    check_daniel()
    check_svg()
    check_merge_and_end()
    check_new_demo_students()
    print(f"{sum(RESULTS)} of {len(RESULTS)} checks passed")
