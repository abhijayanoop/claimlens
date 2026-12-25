# 02: Review and decide a claim

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** A claim that can't be approved automatically pauses in `in_review` with a recommendation and reasons. A reviewer finds it in the queue, corrects findings if needed, then approves or rejects it. The system never rejects a claim (ADR-0001).

**Blocked by:** 01 (Submit a claim and get an automatic approval)

**Status:** ready-for-agent

- [ ] The review queue lists claims in review with their reasons
- [ ] The claim waits indefinitely and is never decided by a timeout
- [ ] A correction is kept beside the system's original finding
- [ ] Approving or rejecting requires a reason and records the reviewer as the decider
- [ ] When two decisions arrive at once, one wins and the other gets a conflict response
- [ ] No path lets the system issue a rejection
