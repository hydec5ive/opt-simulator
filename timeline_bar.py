"""
OPT Timeline Simulator: the short horizontal timeline bar drawn for each scenario.

What this file does
-------------------
bar_range(...) picks ONE date range for all of a profile's bars, so equal
lengths mean equal time across options. bar_svg(...) draws one scenario's bar
as an inline SVG: markers for today, the job start and the approval date, and
one shaded stretch where the outcome overshoots.

Ground rules this file follows
------------------------------
- It draws dates the comparator already returned (key_figures, and events by
  their "kind"). It computes no rule values and decides no outcome: a stretch
  is red only when the comparator marked an event in it as a violation.
- Every date on a bar is also listed as text in the scenario's details, and in
  the bar's own tooltips, so the bar never holds information found nowhere else.
- No Streamlit: everything here can be checked from the command line.
"""

from datetime import date, timedelta
from html import escape

# Palette (see .streamlit/config.toml for the page theme).
INK = "#1B2433"
DOCKET = "#34418F"
SLATE = "#5B6577"
RULE = "#D3D8E0"
AUTHORIZED = "#C5CBE6"     # authorized time: from when work can start to the end of authorized work
OVERSHOOT = "#B7791F"      # warning amber, hatched: work starts after the offer start
VIOLATION = "#A3161A"      # violation red, solid: the comparator marked a violation here

WIDTH, HEIGHT = 250, 94
LEFT, RIGHT = 10, WIDTH - 10
TRACK_Y = 26
MIN_RANGE_DAYS = 14
MERGE_MOVE_DAYS = 5        # a job start moved fewer days than this is drawn as one marker...
MERGE_PIXELS = 14          # ...and so is one whose two triangles would overlap on this bar's scale

LEGEND = ("◆ today · ▼ job start · ▽ original start (moved) · ● approval date (guarantee or ESTIMATE) · "
          "■ filing date · pale blue: authorized time, ending at ▮ or, past the scale, at › · "
          "hatched amber: work starts after the offer start · solid red: a rule is broken")


def parse(value):
    """A date from a date or an ISO string (None stays None)."""
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(value)


def events_of(result, *kinds):
    """The scenario's events of the given kinds."""
    return [event for event in result["events"] if event.get("kind") in kinds]


def offer_start(result, profile):
    """The offer start the scenario compares against, or None."""
    figures = result["key_figures"]
    if figures.get("days_vs_offer_start") is None:
        return None
    return parse(figures.get("compared_job_start") or profile.get("offer_start_date"))


def authorization_end_event(result):
    """The event for the last authorized day on this path: the STEM extension end if any, else the OPT end."""
    ends = events_of(result, "stem_end") or events_of(result, "opt_end")
    return ends[0] if ends else None


def authorization_end(result):
    """Last authorized day on this path, or None."""
    event = authorization_end_event(result)
    return event["date"] if event else None


def authorized_from(result):
    """When authorized time begins on this bar: when work can start, else approval, else the OPT start."""
    work_start = parse(result["key_figures"].get("work_start_date"))
    if work_start:
        return work_start
    starts = [event["date"] for event in events_of(result, "approval")] or \
             [event["date"] for event in events_of(result, "opt_start")]
    return max(starts) if starts else None


def plural_days(count):
    return f"{count} day" if count == 1 else f"{count} days"


def has_violation(result):
    """Whether the comparator marked any event in this scenario as a violation."""
    return any(event["status"] == "violation" for event in result["events"])


def stretch(result, profile, limit_date):
    """The one shaded stretch on the bar, as (start, end, is_violation, tooltip), or None.

    1. Work can start after the offer start: offer start -> work start date.
       Red when the scenario holds a violation, hatched amber otherwise.
    2. Otherwise, a violation: from the last day before it that the scenario
       marks (limit day, last day at a job, STEM deadline) to the violation
       date. A limit exceeded with no job start after it runs to the bar's end
       (end returned as None).
    """
    figures = result["key_figures"]
    offer = offer_start(result, profile)
    work_start = parse(figures.get("work_start_date"))
    if offer and work_start and figures["days_vs_offer_start"] > 0:
        violation = has_violation(result)
        text = f"Work can start {work_start}, {figures['days_vs_offer_start']} calendar days after the {offer} offer start"
        if violation:
            text += "; this scenario breaks a rule (see its details)"
        return offer, work_start, violation, text

    violations = sorted((event for event in result["events"] if event["status"] == "violation"),
                        key=lambda event: event["date"])
    if not violations:
        return None
    first = violations[0]
    job_after = [event for event in events_of(result, "job_start") if event["date"] >= first["date"]]
    if first.get("kind") == "unemployment_limit_exceeded" and not job_after:
        return first["date"], None, True, f"{first['label']} on {first['date']}"
    before = [event["date"] for event in events_of(result, "unemployment_limit_day", "last_day_at_job",
                                                     "stem_deadline", "opt_start")
              if event["date"] < first["date"]]
    if limit_date and limit_date < first["date"]:
        before.append(limit_date)
    start = max(before) if before else first["date"]
    return start, first["date"], True, f"{first['label']} on {first['date']}"


def marker_dates(result, profile, show_authorization, merge_days=MERGE_MOVE_DAYS):
    """(date, shape, label, tooltip) for every marker on this scenario's bar.

    A moved job start closer than merge_days to its original date is one marker.
    """
    figures = result["key_figures"]
    markers = [(event["date"], "today", "today", event["label"]) for event in events_of(result, "today")]
    if result["scenario"] in ("file_now", "file_at_window_close"):
        markers += [(event["date"], "filed", "filed", event["label"])
                    for event in events_of(result, "filed") if event["date"] == figures.get("filing_date")]
    # A job start moved only a few days would sit on top of its original date: draw one marker for both.
    jobs = events_of(result, "job_start")
    moved_by = {}
    for original in events_of(result, "original_job_start"):
        near = [job for job in jobs if 0 <= (job["date"] - original["date"]).days < merge_days]
        if near:
            moved_by[id(near[0])] = (original, (near[0]["date"] - original["date"]).days)
        else:
            markers.append((original["date"], "original", "original", original["label"]))
    for job in jobs:
        if id(job) in moved_by:
            original, days = moved_by[id(job)]
            markers.append((job["date"], "job", f"job (+{plural_days(days)})",
                            f"{job['label']}, {plural_days(days)} after the original {original['date']}"))
        else:
            markers.append((job["date"], "job", "job", job["label"]))
    markers += [(event["date"], "approval", "approval", event["label"]) for event in events_of(result, "approval")]
    if show_authorization:
        end = authorization_end(result)
        if end:
            markers.append((end, "end", "end", "End of authorized work on this path"))
    return markers


def bar_range(results, profile, limit_date, show_authorization):
    """One (start, end) date range shared by all of a profile's bars."""
    dates = []
    for result in results:
        dates += [marker[0] for marker in marker_dates(result, profile, show_authorization)]
        shaded = stretch(result, profile, limit_date)
        if shaded:
            dates += [day for day in shaded[:2] if day]
        if show_authorization:
            dates += [event["date"] for event in events_of(result, "opt_start")]
    if not dates:
        return None
    start, end = min(dates), max(dates)
    span = max((end - start).days, MIN_RANGE_DAYS)
    end = start + timedelta(days=span + max(2, round(span * 0.05)))  # a little room after the last marker
    return start, end


def range_size(start, end):
    """The bar's length in words, e.g. '167 days, about 5 months'."""
    days = (end - start).days
    if days >= 730:
        return f"{days} days, about {round(days / 365)} years"
    if days >= 60:
        return f"{days} days, about {round(days / 30.44)} months"
    return f"{days} days"


def range_text(start, end):
    """The bar's range in words, e.g. '2026-12-01 to 2027-05-17 (167 days, about 5 months)'."""
    return f"{start} to {end} ({range_size(start, end)})"


def shape_svg(kind, x, y):
    """SVG for one marker shape centered at (x, y)."""
    if kind == "today":
        return f'<path d="M{x} {y - 6} L{x + 6} {y} L{x} {y + 6} L{x - 6} {y} Z" fill="{INK}"/>'
    if kind in ("job", "original"):
        # Above the track, pointing down at its date, so it stays visible on the same day as approval.
        tip = y - 5
        fill = INK if kind == "job" else "#FFFFFF"
        return (f'<path d="M{x} {tip} L{x + 6} {tip - 11} L{x - 6} {tip - 11} Z" fill="{fill}" '
                f'stroke="{INK}" stroke-width="1.5"/>')
    if kind == "approval":
        return f'<circle cx="{x}" cy="{y}" r="5.5" fill="{DOCKET}" stroke="#FFFFFF" stroke-width="1.5"/>'
    if kind == "filed":
        return f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" fill="{SLATE}"/>'
    return f'<rect x="{x - 2}" y="{y - 8}" width="4" height="16" fill="{DOCKET}"/>'  # end of authorized work


def bar_svg(result, profile, bar_dates, limit_date, show_authorization, uid):
    """One scenario's bar as an SVG string, with tooltips and an aria-label summary."""
    start, end = bar_dates
    total = (end - start).days or 1

    def x_of(day):
        return round(LEFT + (RIGHT - LEFT) * min(max((day - start).days, 0), total) / total, 1)

    parts = [f'<rect x="{LEFT}" y="{TRACK_Y - 3}" width="{RIGHT - LEFT}" height="6" rx="1" fill="{RULE}"/>']
    spoken = []

    # Authorized time, so the track after work can start reads as time remaining, not as nothing.
    end_event = authorization_end_event(result)
    begins = authorized_from(result)
    extra_markers = []
    if end_event and begins and begins < end and end_event["date"] > start:
        x1, x2 = x_of(max(begins, start)), x_of(min(end_event["date"], end))
        parts.append(f'<rect x="{x1}" y="{TRACK_Y - 3}" width="{max(x2 - x1, 1)}" height="6" '
                     f'fill="{AUTHORIZED}"><title>Authorized time on this path: {begins} to '
                     f'{end_event["date"]}</title></rect>')
        if end_event["date"] > end:
            # Past the scale: an arrow at the right end, and the real end date on its own line.
            parts.append(f'<path d="M{RIGHT - 1} {TRACK_Y - 6} L{RIGHT + 7} {TRACK_Y} L{RIGHT - 1} {TRACK_Y + 6} Z" '
                         f'fill="{DOCKET}"><title>{escape(end_event["label"])}: {end_event["date"]}</title></path>')
            parts.append(f'<text x="{RIGHT + 7}" y="{TRACK_Y + 48}" font-size="10.5" fill="{DOCKET}" '
                         f'text-anchor="end">{escape(end_event["label"])} {end_event["date"]} ›</text>')
            spoken.append(f"{end_event['label']}: {end_event['date']}, past the end of this scale")
        elif not show_authorization:
            extra_markers.append((end_event["date"], "end", "end", end_event["label"]))

    shaded = stretch(result, profile, limit_date)  # end None = runs to the bar's end
    if shaded:
        s_start, s_end, violation, tooltip = shaded
        x1, x2 = x_of(s_start), x_of(s_end or end)
        fill = VIOLATION if violation else f"url(#hatch-{uid})"
        parts.append(f'<rect x="{x1}" y="{TRACK_Y - 6}" width="{max(x2 - x1, 3)}" height="12" fill="{fill}">'
                     f'<title>{escape(tooltip)}</title></rect>')
        if s_end is None:  # open-ended: no marker ends it, so it gets its own label
            parts.append(f'<text x="{x2}" y="{TRACK_Y - 10}" font-size="11.5" fill="{VIOLATION}" '
                         f'text-anchor="end">over limit</text>')
        spoken.append(tooltip)

    # Merge a moved start into one marker when the two triangles would overlap at this scale.
    merge_days = max(MERGE_MOVE_DAYS, int(MERGE_PIXELS * total / (RIGHT - LEFT)) + 1)
    markers = sorted(marker_dates(result, profile, show_authorization, merge_days) + extra_markers,
                     key=lambda marker: marker[0])
    label_rows = [[], []]  # (left, right) spans already used by labels in each row
    for day, shape, label, title in markers:
        x = x_of(day)
        parts.append(f'<g>{shape_svg(shape, x, TRACK_Y)}<title>{escape(title)}: {day}</title></g>')
        spoken.append(f"{title}: {day}")
        # Labels under the track; a label that would overlap an earlier one drops to a second line.
        anchor = "start" if x < LEFT + 20 else "end" if x > RIGHT - 20 else "middle"
        width = len(label) * 6.2 + 6  # rough width at this font size, with a gap
        left = x if anchor == "start" else x - width if anchor == "end" else x - width / 2
        span = (left, left + width)
        free = [row for row in (0, 1) if all(span[1] <= used[0] or span[0] >= used[1] for used in label_rows[row])]
        if not free:
            continue  # both lines taken here; the tooltip and the details still name it
        row = free[0]
        label_rows[row].append(span)
        parts.append(f'<text x="{x}" y="{TRACK_Y + 20 + row * 12}" font-size="11.5" fill="{INK}" '
                     f'text-anchor="{anchor}">{label}</text>')

    # The range, at the ends of the bar, so no one compares two students' bars as if on one scale.
    parts.append(f'<text x="{LEFT}" y="{HEIGHT - 3}" font-size="10.5" fill="{SLATE}">{start}</text>')
    parts.append(f'<text x="{RIGHT}" y="{HEIGHT - 3}" font-size="10.5" fill="{SLATE}" text-anchor="end">{end}</text>')
    parts.append(f'<text x="{(LEFT + RIGHT) / 2}" y="{HEIGHT - 3}" font-size="10.5" fill="{SLATE}" '
                 f'text-anchor="middle">{(end - start).days} days</text>')

    label = escape(f"Timeline for {result['title']}, {range_text(start, end)}. " + "; ".join(spoken))
    defs = (f'<defs><pattern id="hatch-{uid}" width="5" height="5" patternUnits="userSpaceOnUse" '
            f'patternTransform="rotate(45)"><rect width="5" height="5" fill="#FFFFFF"/>'
            f'<rect width="2.6" height="5" fill="{OVERSHOOT}"/></pattern></defs>')
    return (f'<svg class="opt-bar" viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" role="img" aria-label="{label}" '
            f'xmlns="http://www.w3.org/2000/svg" font-family="inherit">{defs}{"".join(parts)}</svg>')
