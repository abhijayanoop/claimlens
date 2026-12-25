# 02: Review and decide a claim

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** A claim that can't be approved automatically pauses in `in_review` with a recommendation and reasons. A reviewer finds it in the queue, corrects findings if needed, then approves or rejects it. The system never rejects a claim (ADR-0001).

**Blocked by:** 01 (Submit a claim and get an automatic approval)

**Status:** resolved

- [x] The review queue lists claims in review with their reasons
- [x] The claim waits indefinitely and is never decided by a timeout
- [x] A correction is kept beside the system's original finding
- [x] Approving or rejecting requires a reason and records the reviewer as the decider
- [x] When two decisions arrive at once, one wins and the other gets a conflict response
- [x] No path lets the system issue a rejection

## Comments

- The Temporal workflow ends at `in_review`; PostgreSQL holds the wait and settles simultaneous decisions with a row lock.
- The recommendation is "approve" only when the approval limit is the sole reason for review, otherwise "reject".
- With no login, the decider is recorded as `reviewer`, not a named person.
- For tickets 03 and 07: if a line checker returns no finding for a line, or a link to a line that does not exist, saving the assessment errors and is retried without end. The claim stays in `assessing` until ticket 03 adds `failed`.
