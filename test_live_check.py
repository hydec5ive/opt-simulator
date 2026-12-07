"""
Checks for the live rule check (live_check.py). Run it with:  python test_live_check.py

Offline checks use real responses saved on 2026-12-03 in test_data/live/ and a fake opener,
so they never touch the network:
  A. The parsers read the eCFR amendment date and five Federal Register documents.
  B. The box state follows the verification date: unverified, green, amber.
  C. Proposed rules never turn the box amber; they are counted separately.
  D. A failed fetch falls back to the cache file, or reports no saved check.
  E. A malformed response is a failure, never a guess.
  F. Nothing student-related can reach a request: the URLs are fixed and the fetch
     functions take no data argument.
  G. The verification count reads rules.json (VERIFIED entries out of all entries).
Live check (only when both hosts answer within 2 seconds; otherwise SKIP):
  H. Both APIs still return the fields the parsers need.
None of the checks modifies a project file (the cache is written to a temporary folder).
"""

import inspect
import io
import json
import socket
import tempfile
from datetime import date, datetime
from pathlib import Path

import live_check
from engine import load_rules

HERE = Path(__file__).parent / "test_data" / "live"
ECFR = json.loads((HERE / "ecfr_214_2.json").read_text())
REGISTER = json.loads((HERE / "federal_register_opt.json").read_text())
RESULTS = []


def report(title, lines, passed):
    print("=" * 78)
    print(f"CHECK {title}")
    for line in lines:
        print(f"   {line}")
    print(f"   {'PASS' if passed else 'FAIL'}\n")
    RESULTS.append(passed)


def fake_opener(responses, seen=None):
    """An opener that answers each URL from `responses` (dict, or an exception to raise)."""
    def opener(request, timeout):
        if seen is not None:
            seen.append((request.full_url, timeout))
        answer = responses[request.full_url]
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())
    return opener


GOOD = {live_check.ECFR_URL: ECFR, live_check.FEDERAL_REGISTER_URL: REGISTER}
DOWN = {live_check.ECFR_URL: socket.timeout("timed out"), live_check.FEDERAL_REGISTER_URL: OSError("no route")}


def fetched_from(responses, cache_path):
    return live_check.fetch_all(opener=fake_opener(responses), cache_path=cache_path)


def check_parsers():
    ecfr = live_check.parse_ecfr(ECFR)
    documents = live_check.parse_federal_register(REGISTER)["documents"]
    lines = [f"eCFR 214.2 latest amendment: {ecfr['latest_amendment_date']}"]
    lines += [f"{d['publication_date']} | {d['type']} | {d['title'][:60]}" for d in documents]
    passed = (ecfr == {"latest_amendment_date": "2026-11-17"} and len(documents) == 5
              and documents[0]["title"] == "Optional Practical Training Fees"
              and documents[0]["type"] == "Proposed Rule")
    report("A: parsers read the saved responses", lines, passed)


def check_states():
    with tempfile.TemporaryDirectory() as folder:
        fetched = fetched_from(GOOD, Path(folder) / "cache.json")
    cases = {None: "unverified", date(2026, 12, 1): "green", date(2026, 11, 17): "green",
             date(2026, 11, 16): "amber", date(2026, 7, 18): "amber"}
    lines, passed = [], True
    for verified_on, expected in cases.items():
        check = live_check.rule_check(verified_on, fetched)
        lines.append(f"verified {verified_on}: {check['state']} (expected {expected}); "
                     f"final rules new: {len(check['final_new'])}, eCFR new: {check['amendment_new']}")
        passed &= check["state"] == expected
    report("B: state follows the verification date (same day is not newer)", lines, passed)


def check_proposed():
    """A Federal Register list with only a proposed rule after D, and no eCFR amendment after D."""
    with tempfile.TemporaryDirectory() as folder:
        fetched = fetched_from(GOOD, Path(folder) / "cache.json")
    fetched["ecfr"]["data"] = {"latest_amendment_date": "2026-09-30"}
    check = live_check.rule_check(date(2026, 10, 1), fetched)
    lines = [f"state: {check['state']}", f"proposed new: {[d['title'] for d in check['proposed_new']]}",
             f"final new: {check['final_new']}"]
    passed = (check["state"] == "green" and len(check["proposed_new"]) == 1 and not check["final_new"])
    # and a final rule after D does turn it amber
    check_final = live_check.rule_check(date(2026, 7, 18), fetched)
    lines.append(f"verified 2026-07-18 with eCFR older: {check_final['state']}, final new: "
                 f"{[d['title'][:40] for d in check_final['final_new']]}")
    passed &= check_final["state"] == "amber" and len(check_final["final_new"]) == 1  # the 2026-07-20 final rule
    report("C: proposed rules don't turn the box amber; a final rule does", lines, passed)


def check_fallback():
    lines, passed = [], True
    with tempfile.TemporaryDirectory() as folder:
        cache = Path(folder) / "cache.json"
        empty = fetched_from(DOWN, cache)
        lines.append(f"no cache: ok={[empty[s]['ok'] for s in empty]}, state "
                     f"{live_check.rule_check(date(2026, 12, 1), empty)['state']}")
        passed &= not any(empty[s]["ok"] for s in empty)
        passed &= live_check.rule_check(date(2026, 12, 1), empty)["state"] == "incomplete"

        stamp = datetime(2026, 12, 3, 9, 5).astimezone()
        live_check.fetch_source("ecfr", fake_opener(GOOD), cache, now=stamp)
        live_check.fetch_source("federal_register", fake_opener(GOOD), cache, now=stamp)
        saved = json.loads(cache.read_text())
        lines.append(f"cache file holds: {sorted(saved)} fetched_at {saved['ecfr']['fetched_at']}")
        later = fetched_from(DOWN, cache)
        check = live_check.rule_check(date(2026, 12, 1), later)
        lines.append(f"after a failure: live={[later[s]['live'] for s in later]}, "
                     f"fetched_at={later['ecfr']['fetched_at']}, state {check['state']}, "
                     f"unreachable {check['unreachable']}")
        passed &= (all(later[s]["ok"] and not later[s]["live"] for s in later)
                   and later["ecfr"]["fetched_at"] == stamp.isoformat(timespec="seconds")
                   and check["state"] == "green" and len(check["unreachable"]) == 2)
    report("D: failure falls back to the last saved check", lines, passed)


def check_malformed():
    bad = {live_check.ECFR_URL: {"meta": {"section": "214.2"}},
           live_check.FEDERAL_REGISTER_URL: {"results": [{"title": "No date", "type": "Rule"}]}}
    with tempfile.TemporaryDirectory() as folder:
        cache = Path(folder) / "cache.json"
        fetched = fetched_from(bad, cache)
        written = cache.exists()
    lines = [f"{s}: ok={fetched[s]['ok']}, error={fetched[s]['error']}" for s in fetched]
    passed = not any(fetched[s]["ok"] for s in fetched) and not written
    report("E: malformed responses are failures", lines, passed)


def check_no_student_data():
    seen = []
    with tempfile.TemporaryDirectory() as folder:
        live_check.fetch_all(opener=fake_opener(GOOD, seen), cache_path=Path(folder) / "cache.json")
    parameters = {name: list(inspect.signature(getattr(live_check, name)).parameters)
                  for name in ("fetch_source", "fetch_all")}
    lines = [f"requests sent: {[(url[:60] + '…', timeout) for url, timeout in seen]}",
             f"parameters: {parameters}"]
    passed = (sorted(url for url, _ in seen) == sorted([live_check.ECFR_URL, live_check.FEDERAL_REGISTER_URL])
              and all(timeout == 5 for _, timeout in seen)
              and parameters == {"fetch_source": ["source", "opener", "cache_path", "now"],
                                 "fetch_all": ["opener", "cache_path"]})
    report("F: only the two fixed queries, 5-second timeout, no data argument", lines, passed)


def check_count():
    rules = load_rules()
    verified, total = live_check.verified_count(rules)
    sample = {"a": {"verification_status": "VERIFIED"}, "b": {"c": {"verification_status": "UNKNOWN"}},
              "_note": "text"}
    lines = [f"rules.json: {verified} of {total} verified; _last_reviewed = {rules['_last_reviewed']!r} "
             f"-> {live_check.review_date(rules)}", f"sample: {live_check.verified_count(sample)}"]
    passed = (total == 31 and live_check.verified_count(sample) == (1, 2)
              and live_check.review_date({"_last_reviewed": "2026-12-03"}) == date(2026, 12, 3)
              and live_check.review_date({"_last_reviewed": "NOT YET REVIEWED"}) is None)
    report("G: verification count and date come from rules.json", lines, passed)


def network_available():
    for host in ("www.ecfr.gov", "www.federalregister.gov"):
        try:
            socket.create_connection((host, 443), timeout=2).close()
        except OSError:
            return False
    return True


def check_live():
    if not network_available():
        print("=" * 78 + "\nCHECK H: live APIs\n   SKIP (offline)\n")
        return
    with tempfile.TemporaryDirectory() as folder:
        fetched = live_check.fetch_all(cache_path=Path(folder) / "cache.json")
    lines = [f"{s}: live={fetched[s]['live']}, error={fetched[s]['error']}" for s in fetched]
    if fetched["ecfr"]["ok"]:
        lines.append(f"eCFR 214.2 latest amendment: {fetched['ecfr']['data']['latest_amendment_date']}")
    if fetched["federal_register"]["ok"]:
        lines.append(f"Federal Register documents: {len(fetched['federal_register']['data']['documents'])}")
    report("H: live APIs still return the fields we read", lines, all(fetched[s]["live"] for s in fetched))


if __name__ == "__main__":
    check_parsers()
    check_states()
    check_proposed()
    check_fallback()
    check_malformed()
    check_no_student_data()
    check_count()
    check_live()
    print(f"{sum(RESULTS)} of {len(RESULTS)} checks passed")
