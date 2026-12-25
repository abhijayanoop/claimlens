# 03: Refuse, fail, retry and survive a crash

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Claims that can't be assessed at all end as `refused` and say what was unusable. Technical faults are retried, then end as `failed`, and an operator can retry them. Killing a worker loses nothing.

**Blocked by:** 01 (Submit a claim and get an automatic approval)

**Status:** ready-for-agent

- [ ] No car in any photo, or a bill with nothing readable, leads to `refused` with a reason
- [ ] An outage is retried with backoff for up to an hour, then the claim becomes `failed`
- [ ] Retrying a failed claim returns it to `assessing`; retrying any other state is turned away
- [ ] Neither refused nor failed claims appear in the review queue
- [ ] A test kills the worker mid-assessment and shows the claim finishes without repeating completed steps
- [ ] Running any step twice leaves the same stored result
