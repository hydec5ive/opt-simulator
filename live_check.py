"""
Live rule check: two read-only queries to official, keyless government APIs.

  eCFR              the latest amendment date of 8 CFR 214.2
  Federal Register  the newest five DHS documents that mention "optional practical training"

What this module promises:
  1. Both queries are fixed text (the URL constants below). No function here takes any
     student data, so nothing a student enters can be sent.
  2. Live data never changes a calculation. Nothing in engine.py or comparator.py reads it;
     it only decides which box the page shows at the top.
  3. One try per source, 5-second timeout, no retries. On failure the last successful
     result is read from live_check_cache.json (with its fetch time); if there is none,
     the source is reported as unreachable. The app works offline either way.

rule_check() is a pure function: it compares the fetched dates against the date a person
last verified rules.json (_last_reviewed) and returns what the box should say.
"""

import json
import urllib.request
from datetime import date, datetime
from pathlib import Path

ECFR_URL = ("https://www.ecfr.gov/api/versioner/v1/versions/title-8.json"
            "?part=214&section=214.2")
FEDERAL_REGISTER_URL = (
    "https://www.federalregister.gov/api/v1/documents.json"
    "?conditions[term]=%22optional+practical+training%22"
    "&conditions[agencies][]=homeland-security-department"
    "&order=newest&per_page=5"
    "&fields[]=title&fields[]=type&fields[]=publication_date&fields[]=html_url&fields[]=document_number")
SOURCES = {"ecfr": ("eCFR", ECFR_URL), "federal_register": ("the Federal Register", FEDERAL_REGISTER_URL)}

TIMEOUT_SECONDS = 5
USER_AGENT = "opt-simulator-class-project"  # generic: no name, email or other contact detail
CACHE_PATH = Path(__file__).with_name("live_check_cache.json")

FINAL_RULE = "Rule"
PROPOSED_RULE = "Proposed Rule"


# ---------------------------------------------------------------------------
# Parsers: read only the fields we use; anything missing is a failure, never a guess
# ---------------------------------------------------------------------------

def iso_date(text, field):
    try:
        return date.fromisoformat(str(text)).isoformat()
    except ValueError:
        raise ValueError(f"{field} is not a date: {text!r}")


def parse_ecfr(data):
    """eCFR versioner response -> {"latest_amendment_date": "YYYY-MM-DD"}."""
    meta = data.get("meta") if isinstance(data, dict) else None
    if not isinstance(meta, dict) or "latest_amendment_date" not in meta:
        raise ValueError("eCFR response has no meta.latest_amendment_date")
    if meta.get("section") != "214.2":
        raise ValueError(f"eCFR response is for section {meta.get('section')!r}, not 214.2")
    return {"latest_amendment_date": iso_date(meta["latest_amendment_date"], "latest_amendment_date")}


def parse_federal_register(data):
    """Federal Register documents response -> {"documents": [{title, type, publication_date, html_url}]}."""
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise ValueError("Federal Register response has no results list")
    documents = []
    for item in results:
        missing = [key for key in ("title", "type", "publication_date", "html_url") if not item.get(key)]
        if missing:
            raise ValueError(f"Federal Register document is missing {', '.join(missing)}")
        documents.append({"title": item["title"], "type": item["type"],
                          "publication_date": iso_date(item["publication_date"], "publication_date"),
                          "html_url": item["html_url"]})
    return {"documents": documents}


PARSERS = {"ecfr": parse_ecfr, "federal_register": parse_federal_register}


# ---------------------------------------------------------------------------
# Fetching and the cache file
# ---------------------------------------------------------------------------

def read_cache(cache_path):
    try:
        return json.loads(Path(cache_path).read_text())
    except (OSError, ValueError):
        return {}


def write_cache(cache_path, source, entry):
    cache = read_cache(cache_path)
    cache[source] = entry
    try:
        Path(cache_path).write_text(json.dumps(cache, indent=2))
    except OSError:
        pass  # a read-only folder only means no fallback next time


def fetch_source(source, opener=urllib.request.urlopen, cache_path=CACHE_PATH, now=None):
    """Fetch one source once. Returns {ok, live, data, fetched_at, error}.

    ok: there is data to show (live, or from the cache). live: it was fetched just now.
    The only inputs are which fixed source, how to open it (tests pass a fake) and where
    the cache lives, so there is no way to pass student data into a request."""
    name, url = SOURCES[source]
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        with opener(request, timeout=TIMEOUT_SECONDS) as response:
            data = PARSERS[source](json.loads(response.read().decode("utf-8")))
    except Exception as error:  # timeout, DNS, HTTP error, bad JSON, missing field: all the same to the page
        cached = read_cache(cache_path).get(source)
        if cached and "data" in cached and "fetched_at" in cached:
            return {"ok": True, "live": False, "data": cached["data"], "fetched_at": cached["fetched_at"],
                    "error": str(error)}
        return {"ok": False, "live": False, "data": None, "fetched_at": None, "error": str(error)}
    fetched_at = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    write_cache(cache_path, source, {"data": data, "fetched_at": fetched_at})
    return {"ok": True, "live": True, "data": data, "fetched_at": fetched_at, "error": None}


def fetch_all(opener=urllib.request.urlopen, cache_path=CACHE_PATH):
    return {source: fetch_source(source, opener, cache_path) for source in SOURCES}


# ---------------------------------------------------------------------------
# The verification date and count (read from rules.json, set by a person)
# ---------------------------------------------------------------------------

def review_date(rules):
    """rules.json _last_reviewed as a date, or None while it is not a date (e.g. "NOT YET REVIEWED")."""
    try:
        return date.fromisoformat(str(rules.get("_last_reviewed", "")))
    except ValueError:
        return None


def verified_count(rules):
    """(entries with verification_status VERIFIED, entries with any verification_status)."""
    statuses = []

    def walk(node):
        for key, value in node.items():
            if isinstance(value, dict):
                if "verification_status" in value:
                    statuses.append(value["verification_status"])
                else:
                    walk(value)
    walk(rules)
    return statuses.count("VERIFIED"), len(statuses)


# ---------------------------------------------------------------------------
# The decision: which box to show
# ---------------------------------------------------------------------------

def rule_check(verified_on, fetched):
    """Compare fetched dates with the verification date. Pure: no I/O.

    state:
      unverified  no verification date is set, so nothing can be called new
      amber       a final rule, or an eCFR amendment of 214.2, is dated after verified_on
      green       both sources answered (live or cached) and neither has anything after verified_on
      incomplete  nothing amber, but a source has no data at all, so "no changes" can't be claimed
    Proposed rules after verified_on never turn the box amber; they are counted separately.
    A document dated the same day as verified_on is not newer."""
    ecfr, register = fetched["ecfr"], fetched["federal_register"]
    amendment = ecfr["data"]["latest_amendment_date"] if ecfr["ok"] else None
    documents = register["data"]["documents"] if register["ok"] else []

    def newer(day):
        return verified_on is not None and date.fromisoformat(day) > verified_on

    listed = [dict(document, new=newer(document["publication_date"])) for document in documents]
    final_new = [d for d in listed if d["new"] and d["type"] == FINAL_RULE]
    proposed_new = [d for d in listed if d["new"] and d["type"] == PROPOSED_RULE]
    amendment_new = amendment is not None and newer(amendment)

    if verified_on is None:
        state = "unverified"
    elif final_new or amendment_new:
        state = "amber"
    elif ecfr["ok"] and register["ok"]:
        state = "green"
    else:
        state = "incomplete"
    return {"state": state, "verified_on": verified_on, "amendment_date": amendment,
            "amendment_new": amendment_new, "documents": listed, "final_new": final_new,
            "proposed_new": proposed_new,
            "unreachable": [s for s in SOURCES if not fetched[s]["live"]]}
