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
DOCKET_LIGHT = "#7C8BE0"
SLATE = "#5B6577"
MUTED = "#8A93A6"
RULE = "#E6E9F2"           # the empty track
GRID = "#EEF1F6"
AUTHORIZED = "#BFC7EE"     # authorized time (kept for reference; drawn as a gradient)
APPROVAL = "#0F766E"       # approval date (guarantee or ESTIMATE)
OVERSHOOT = "#B7791F"      # warning amber, hatched: work starts after the offer start
VIOLATION = "#A3161A"      # violation red, striped: the comparator marked a violation here

WIDTH, HEIGHT = 760, 104   # drawn full width, one row per option, so text stays readable
LEFT, RIGHT = 14, WIDTH - 26
TRACK_Y = 60
TRACK_H = 12               # track thickness (display only)
PILL_H = 17
PILL_ROWS = (TRACK_Y - 30, TRACK_Y - 51)   # top edge of each tag row, nearest the track first
MIN_RANGE_DAYS = 14
MERGE_MOVE_DAYS = 5        # a job start moved fewer days than this is drawn as one marker...
MERGE_PIXELS = 14          # ...and so is one whose two markers would overlap on this bar's scale

LEGEND = ("**Tags** above the timeline name each date: **Today**, **Job** (job start; a dashed tag is the original "
          "start before it moved), **Approval** (premium guarantee or normal-processing ESTIMATE), **Filed**, and "
          "**End** (end of authorized work).  \n"
          "**Blue band:** authorized time, from when work can start. An arrow at the right means it continues past "
          "the scale.  \n"
          "**Striped amber:** work starts after the offer start.  **Striped red:** a rule is broken.  \n"
          "Every option for a student uses the same calendar, so you can compare them top to bottom. Hover any tag "
          "or band for its exact date.")
# Added to the legend only when a bar shows an approval window (an application not approved yet).
LEGEND_WINDOW = ("  \n**Window opens** is the earliest approval that keeps that option within the rules; approval "
                 "can come any day up to the **Approval** tag.")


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
    # An option that depends on approval timing: where its approval window opens (it closes at "Approval").
    markers += [(event["date"], "window", "window opens", event["label"])
                for event in events_of(result, "approval_window_opens")]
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


TAG_STYLE = {  # kind -> (tag fill, tag text, tag border or None, tag word)
    "today": (INK, "#FFFFFF", None, "Today"),
    "job": (DOCKET, "#FFFFFF", None, "Job"),
    "original": ("#FFFFFF", DOCKET, DOCKET, "Original"),
    "approval": (APPROVAL, "#FFFFFF", None, "Approval"),
    "window": ("#FFFFFF", APPROVAL, APPROVAL, "Window opens"),  # earliest approval that stays within the rules
    "filed": (SLATE, "#FFFFFF", None, "Filed"),
    "end": ("#FFFFFF", DOCKET, DOCKET, "End"),
}


def shape_svg(kind, x, y):
    """SVG for the dot on the track at (x, y), in the tag's color, with a white ring."""
    fill, _, border, _ = TAG_STYLE.get(kind, TAG_STYLE["end"])
    if kind == "today":
        return (f'<circle cx="{x}" cy="{y}" r="9" fill="{INK}" opacity="0.12"/>'
                f'<circle cx="{x}" cy="{y}" r="5" fill="{INK}" stroke="#FFFFFF" stroke-width="2"/>')
    if kind == "end":
        return f'<rect x="{x - 2.5}" y="{y - 10}" width="5" height="20" rx="2.5" fill="{DOCKET}" stroke="#FFFFFF" stroke-width="1.5"/>'
    if kind == "original":
        return (f'<circle cx="{x}" cy="{y}" r="5" fill="#FFFFFF" stroke="{DOCKET}" stroke-width="2" '
                f'stroke-dasharray="2 1.6"/>')
    if kind == "window":
        return (f'<circle cx="{x}" cy="{y}" r="5" fill="#FFFFFF" stroke="{APPROVAL}" stroke-width="2"/>')
    if kind == "filed":
        return f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" rx="2" fill="{fill}" stroke="#FFFFFF" stroke-width="2"/>'
    return f'<circle cx="{x}" cy="{y}" r="6" fill="{fill}" stroke="#FFFFFF" stroke-width="2.5"/>'


def tag_text(kind, label):
    """The tag's words: the marker's own label, capitalized (e.g. 'Job (+2 days)')."""
    return label[:1].upper() + label[1:] if label else TAG_STYLE.get(kind, TAG_STYLE["end"])[3]


def tag_svg(kind, text, left, top, x):
    """A rounded tag with its stem down to the track at x."""
    fill, color, border, _ = TAG_STYLE.get(kind, TAG_STYLE["end"])
    width = tag_width(text)
    stroke = f' stroke="{border}" stroke-width="1.2"' + (' stroke-dasharray="3 2"' if kind == "original" else "") \
        if border else ""
    stem_top = top + PILL_H
    return (f'<line x1="{x}" y1="{stem_top}" x2="{x}" y2="{TRACK_Y - 6}" stroke="{fill if not border else border}" '
            f'stroke-width="1.2" opacity="0.55"/>'
            f'<rect x="{left}" y="{top}" width="{width}" height="{PILL_H}" rx="{PILL_H / 2}" fill="{fill}"{stroke}/>'
            f'<text x="{left + width / 2}" y="{top + 12.2}" font-size="10.5" font-weight="700" fill="{color}" '
            f'text-anchor="middle" letter-spacing="0.2">{escape(text)}</text>')


def tag_width(text):
    return round(len(text) * 6.1 + 18, 1)


def month_ticks(start, end):
    """(date, label) ticks for the axis: months for short ranges, years for long ones (display only)."""
    days = (end - start).days
    ticks = []
    if days > 540:
        for year in range(start.year + 1, end.year + 1):
            ticks.append((date(year, 1, 1), str(year)))
        return ticks
    year, month = start.year, start.month
    while True:
        month += 1
        if month > 12:
            year, month = year + 1, 1
        day = date(year, month, 1)
        if day >= end:
            break
        label = day.strftime("%b")
        if month == 1:
            label += f" \u2019{str(year)[2:]}"
        ticks.append((day, label))
    if days < 45:  # a few weeks: weekly-ish ticks read better than one month line
        ticks = []
        step = 7
        day = start + timedelta(days=step)
        while day < end:
            ticks.append((day, day.strftime("%b %-d")))
            day += timedelta(days=step)
    if len(ticks) > 12:
        ticks = ticks[::2]
    return ticks


def bar_svg(result, profile, bar_dates, limit_date, show_authorization, uid):
    """One scenario's bar as an SVG string, with tooltips and an aria-label summary."""
    start, end = bar_dates
    total = (end - start).days or 1
    half = TRACK_H / 2

    def x_of(day):
        return round(LEFT + (RIGHT - LEFT) * min(max((day - start).days, 0), total) / total, 1)

    defs = (f'<defs>'
            f'<linearGradient id="auth-{uid}" x1="0" x2="1" y1="0" y2="0">'
            f'<stop offset="0" stop-color="{DOCKET_LIGHT}"/><stop offset="1" stop-color="{DOCKET}"/></linearGradient>'
            f'<pattern id="stripe-red-{uid}" width="6" height="6" patternUnits="userSpaceOnUse" '
            f'patternTransform="rotate(45)"><rect width="6" height="6" fill="{VIOLATION}"/>'
            f'<rect width="2.2" height="6" fill="#C9393D"/></pattern>'
            f'<pattern id="hatch-{uid}" width="6" height="6" patternUnits="userSpaceOnUse" '
            f'patternTransform="rotate(45)"><rect width="6" height="6" fill="#FBF1D3"/>'
            f'<rect width="2.6" height="6" fill="{OVERSHOOT}"/></pattern>'
            f'</defs>')

    parts = []
    # Calendar grid and axis labels.
    for day, text in month_ticks(start, end):
        x = x_of(day)
        parts.append(f'<line x1="{x}" y1="{TRACK_Y - 14}" x2="{x}" y2="{TRACK_Y + 14}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{x}" y="{TRACK_Y + 27}" font-size="11" fill="{MUTED}" text-anchor="middle">{text}</text>')
    parts.append(f'<rect x="{LEFT}" y="{TRACK_Y - half}" width="{RIGHT - LEFT}" height="{TRACK_H}" rx="{half}" '
                 f'fill="{RULE}"/>')
    spoken = []

    # Authorized time, so the track after work can start reads as time remaining, not as nothing.
    end_event = authorization_end_event(result)
    begins = authorized_from(result)
    extra_markers = []
    if end_event and begins and begins < end and end_event["date"] > start:
        x1, x2 = x_of(max(begins, start)), x_of(min(end_event["date"], end))
        parts.append(f'<rect x="{x1}" y="{TRACK_Y - half}" width="{max(x2 - x1, 1)}" height="{TRACK_H}" '
                     f'rx="{half}" fill="url(#auth-{uid})"><title>Authorized time on this path: {begins} to '
                     f'{end_event["date"]}</title></rect>')
        if end_event["date"] > end:
            # Past the scale: a chevron at the right end, and the real end date in words.
            parts.append(f'<path d="M{RIGHT + 2} {TRACK_Y - 7} L{RIGHT + 11} {TRACK_Y} L{RIGHT + 2} {TRACK_Y + 7}" '
                         f'fill="none" stroke="{DOCKET}" stroke-width="2.4" stroke-linecap="round" '
                         f'stroke-linejoin="round"><title>{escape(end_event["label"])}: {end_event["date"]}</title></path>')
            parts.append(f'<text x="{RIGHT + 11}" y="{HEIGHT - 4}" font-size="11" font-weight="700" fill="{DOCKET}" '
                         f'text-anchor="end">{escape(end_event["label"])} {end_event["date"]} ›</text>')
            spoken.append(f"{end_event['label']}: {end_event['date']}, past the end of this scale")
        elif not show_authorization:
            extra_markers.append((end_event["date"], "end", "end", end_event["label"]))

    shaded = stretch(result, profile, limit_date)  # end None = runs to the bar's end
    open_end_x = None
    if shaded:
        s_start, s_end, violation, tooltip = shaded
        x1, x2 = x_of(s_start), x_of(s_end or end)
        fill = f"url(#stripe-red-{uid})" if violation else f"url(#hatch-{uid})"
        parts.append(f'<rect x="{x1}" y="{TRACK_Y - half - 2}" width="{max(x2 - x1, 5)}" height="{TRACK_H + 4}" '
                     f'rx="{half + 2}" fill="{fill}"><title>{escape(tooltip)}</title></rect>')
        if s_end is None:  # open-ended: no marker ends it, so it gets its own tag (placed with the others below)
            open_end_x = x2
        spoken.append(tooltip)

    # Merge a moved start into one marker when the two markers would overlap at this scale.
    merge_days = max(MERGE_MOVE_DAYS, int(MERGE_PIXELS * total / (RIGHT - LEFT)) + 1)
    markers = sorted(marker_dates(result, profile, show_authorization, merge_days) + extra_markers,
                     key=lambda marker: marker[0])
    used_rows = [[] for _ in PILL_ROWS]  # (left, right) spans already used by tags in each row
    dots, tags = [], []
    for day, shape, label, title in markers:
        x = x_of(day)
        dots.append(f'<g>{shape_svg(shape, x, TRACK_Y)}<title>{escape(title)}: {day}</title></g>')
        spoken.append(f"{title}: {day}")
        # Tags above the track, centered on the date but kept inside the card; a crowded tag moves up a row.
        text = tag_text(shape, label)
        width = tag_width(text)
        left = min(max(x - width / 2, 2), WIDTH - 2 - width)
        span = (left - 3, left + width + 3)
        free = [row for row in range(len(PILL_ROWS))
                if all(span[1] <= used[0] or span[0] >= used[1] for used in used_rows[row])]
        if not free:
            continue  # both rows taken here; the dot, its tooltip and the details still name it
        row = free[0]
        used_rows[row].append(span)
        tags.append(f'<g>{tag_svg(shape, text, left, PILL_ROWS[row], x)}<title>{escape(title)}: {day}</title></g>')
    if open_end_x is not None:  # the "Over limit" tag, right-aligned to where the red stretch runs off the scale
        text = "Over limit"
        width = tag_width(text)
        left = min(open_end_x - width, WIDTH - 2 - width)
        span = (left - 3, left + width + 3)
        for row in range(len(PILL_ROWS)):
            if all(span[1] <= used[0] or span[0] >= used[1] for used in used_rows[row]):
                used_rows[row].append(span)
                top = PILL_ROWS[row]
                tags.append(f'<line x1="{open_end_x - 6}" y1="{top + PILL_H}" x2="{open_end_x - 6}" y2="{TRACK_Y - 8}" '
                            f'stroke="{VIOLATION}" stroke-width="1.2" opacity="0.55"/>'
                            f'<rect x="{left}" y="{top}" width="{width}" height="{PILL_H}" rx="{PILL_H / 2}" '
                            f'fill="{VIOLATION}"/><text x="{left + width / 2}" y="{top + 12.2}" font-size="10.5" '
                            f'font-weight="700" fill="#FFFFFF" text-anchor="middle">{text}</text>')
                break
    parts += tags + dots  # dots last, so they sit on top of the stems

    label = escape(f"Timeline for {result['title']}, {range_text(start, end)}. " + "; ".join(spoken))
    return (f'<svg class="opt-bar" viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" role="img" aria-label="{label}" '
            f'xmlns="http://www.w3.org/2000/svg" font-family="inherit">{defs}{"".join(parts)}</svg>')
