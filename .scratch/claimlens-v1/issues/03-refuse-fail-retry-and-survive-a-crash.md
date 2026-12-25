# 03: Refuse, fail, retry and survive a crash

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Claims that can't be assessed at all end as `refused` and say what was unusable. Technical faults are retried, then end as `failed`, and an operator can retry them. Killing a worker loses nothing.

**Blocked by:** 01 (Submit a claim and get an automatic approval)

**Status:** resolved

- [x] No car in any photo, or a bill with nothing readable, leads to `refused` with a reason
- [x] An outage is retried with backoff for up to an hour, then the claim becomes `failed`
- [x] Retrying a failed claim returns it to `assessing`; retrying any other state is turned away
- [x] Neither refused nor failed claims appear in the review queue
- [x] A test kills the worker mid-assessment and shows the claim finishes without repeating completed steps
- [x] Running any step twice leaves the same stored result

## Comments

- "No car" means the detector returned no detections. "Nothing readable" means the bill has no lines.
- The hour is per step, counted from when the step is scheduled. A claim whose step is already scheduled when the worker is down for over an hour ends `failed`; a claim no worker has picked up yet just waits.
- A killed worker's step is redone after the two-minute step timeout. Ticket 15's 60-90 second recording needs that shorter (for example, activity heartbeats).
- The crash test runs on a real local Temporal server and takes about two minutes: the time-skipping server stays locked after losing a worker.
- For ticket 07: a line checker that returns no finding for a line now ends the claim as `failed` after an hour.
