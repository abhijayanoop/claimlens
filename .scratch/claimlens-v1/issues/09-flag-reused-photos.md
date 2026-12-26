# 09: Flag reused photos

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** A photo already used in another claim sends the claim to review, with both photos available side by side.

**Blocked by:** 02 (Review and decide a claim); 06 (Show detected damage on a claim)

**Status:** resolved

- [x] Checks run in order: exact file hash, DINOv2 shortlist through pgvector, then keypoint matching to confirm
- [x] Cropped, resized and recompressed copies are caught
- [x] Photos of two different but similar cars are not flagged
- [x] The same photo twice within one claim is counted once and not flagged
- [x] Photos from refused claims are ignored; those from claims in any other state are compared
- [x] Photos are saved before the check, and two claims submitted together with the same photo can't both miss it
- [x] Retrying a failed claim does not match its own photos
- [x] The match cut-offs are config values, and keypoint matching can be switched off for the evaluation

## Comments

- "Similar cars are not flagged" is measured, not proven. Over 150 dataset photos against their 10 most similar, different cars lined up at most 0.09 of their keypoints and edited copies at least 0.12; the cut-off is 0.1. The margin is thin, so ticket 13 should tune `PHOTO_KEYPOINT_SHARE`. The tests use generated images.
- DINOv2 has only run locally on the GPU, not inside the detector container.
- With `PHOTO_KEYPOINT_CHECK=off`, raise `PHOTO_SIMILARITY` too (ticket 13).
- Only the 20 most alike photos are compared.
- For ticket 10: `reused_photos` on a claim pairs photo IDs, and `GET /photos/{id}` serves them. It does not name the original's claim.

