# Updating processing_times.json

The simulator estimates when a pending OPT application is likely to be
decided under normal processing. It needs one number from USCIS, and a person
has to enter it by hand. The USCIS API blocks automated requests, and the app
never goes online, so it only knows what is in this file.

If the number is blank, the app says "processing time has not been entered
yet" and shows no estimate. That is the intended behavior.

## How to look up the number

1. Open https://egov.uscis.gov/processing-times/ in a normal web browser.
2. **Form:** choose **I-765**.
3. **Form Category:** choose **Based on a request by a qualified F-1 academic
   student [(c)(3)]**.
4. **Field Office or Service Center:** choose **Service Center Operations
   (SCOPS)**. (A banner on the page explains that a specific service center
   location is no longer an accurate representation of where a case is
   processed.)
5. Write down the time shown, in months.
6. Check what percentile USCIS says the time represents (on 2026-12-02 it
   said 80% of cases are completed within this time).

## How to update the file

Open `processing_times.json` and change only these fields:

| Field | What to enter | Example |
|---|---|---|
| `service_centers` → `Service Center Operations (SCOPS)` → `months_estimate` | The number from step 5, without quotes | `6` |
| `service_centers` → `Service Center Operations (SCOPS)` → `verification_status` | `"VERIFIED"` once you have checked it on the page | `"VERIFIED"` |
| `percentile_completed_within` | The percentile from step 6, without quotes | `80` |
| `looked_up_date` | Today's date, in quotes, as YYYY-MM-DD | `"2026-12-02"` |
| `looked_up_by` | Your name, in quotes | `"Harry"` |
| `_uscis_caveat` | USCIS's wording about the percentile, if it changed | |

The service center name in this file must match the `service_center` value in
`profiles.json` exactly, or the app will say no time was entered for that
center.

## Check your change

Run `python test_engine.py`. Arjun's section should show a line starting with
`ESTIMATE:` that includes your looked-up date, and check F should pass. If the
script errors, check for a missing comma or quote in the file.

Look the number up again before any demo. USCIS updates these times
regularly, and `looked_up_date` shows how old the number is.
