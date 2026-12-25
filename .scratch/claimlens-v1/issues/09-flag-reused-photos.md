# 09: Flag reused photos

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** A photo already used in another claim sends the claim to review, with both photos available side by side.

**Blocked by:** 02 (Review and decide a claim); 06 (Show detected damage on a claim)

**Status:** ready-for-agent

- [ ] Checks run in order: exact file hash, DINOv2 shortlist through pgvector, then keypoint matching to confirm
- [ ] Cropped, resized and recompressed copies are caught
- [ ] Photos of two different but similar cars are not flagged
- [ ] The same photo twice within one claim is counted once and not flagged
- [ ] Photos from refused claims are ignored; those from claims in any other state are compared
- [ ] Photos are saved before the check, and two claims submitted together with the same photo can't both miss it
- [ ] Retrying a failed claim does not match its own photos
- [ ] The match cut-offs are config values, and keypoint matching can be switched off for the evaluation
