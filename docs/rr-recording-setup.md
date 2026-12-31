# Recording R-R for DFA-α1 (Phase B)

DFA-α1 needs beat-to-beat R-R intervals during the run. A watch may not write
R-R to activity FITs on its own — if yours does not, run a Connect IQ field that
does.

## Setup (wrist optical, no chest strap)

1. Install **HRV RR Interval Recorder** from the Connect IQ store on the watch.
2. Add it as a data field (or app) to your running activity profile.
3. Run normally — it logs beat-to-beat R-R into the activity FIT.

## For trustworthy thresholds

- **Do a progressive / ramp effort** (gradual build from easy to hard). DFA-α1
  threshold detection needs the intensity to sweep through the thresholds, so a
  steady easy run usually yields no crossing (`quality='low'`).
- Wrist optical R-R is noisy; expect many activities flagged `quality='insufficient'`
  (artifact rate over 5%). A **chest strap (HRM-Pro / Polar H10)** gives much
  cleaner R-R and more reliable α1 — the pipeline is identical, no code change.
  Switch to it if optical proves too noisy.

## Pull it into the tracker

After a recorded run syncs to Garmin Connect:

    opentrainer sync backfill-rr      # downloads FITs, extracts R-R, computes DFA-α1

Only running activities with no R-R yet are fetched, so it is safe to re-run
(it resumes). Activities recorded without the R-R field are skipped.

Then open the dashboard → Lactate Threshold page: HRVT1 / HRVT2 points appear for
runs whose R-R was clean enough (`quality='ok'`).

## First-recording check (one-off)

The first time you record with a new app, confirm the R-R parser sees its data:

1. `opentrainer sync backfill-rr --limit 1`
2. If it logs `no R-R in FIT`, the recorder stored R-R under a developer-field
   name our heuristic did not match. Inspect the FIT's field names and extend
   `_RR_NAME_HINTS` (or the `hrv`-message handling) in
   `src/opentrainer/parsers/fit_rr.py`, with a test using the real field name.
3. Re-run and confirm an `lt_estimates` row with `method='dfa_a1'` and sensible
   HRVT values appears on the dashboard.
