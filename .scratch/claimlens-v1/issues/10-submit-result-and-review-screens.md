# 10: Submit, result and review screens

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Three plain React screens cover the whole flow: submit a claim, see its result, and work the review queue. If the schedule slips, cut the submit screen first.

**Blocked by:** 07 (Give every bill line a finding); 09 (Flag reused photos)

**Status:** resolved

- [x] The submit screen uploads photos and a bill, and shows upload errors
- [x] The result screen updates as the claim state changes
- [x] Selecting a bill line highlights the photo area behind it, or names its linked line
- [x] Reused photos appear beside the originals
- [x] A reviewer can correct findings and decide with a reason, and is told if someone else already decided
- [x] Screens work by keyboard, and findings are not shown by colour alone
- [x] Bill text is always displayed as plain text

## Comments

- The screens are in `web/`; the API serves the build. There is no `npm run dev` proxy.
- Checked in Edge against a real API, worker, PostgreSQL and Temporal with fake models. Not checked with real models, a screen reader, or a phone-width screen.
- The screen tests' DOM puts no file contents in a form, so only the Edge run covered real uploads.
- Review reasons from the API name photos by ID, so a reused photo's reason shows two long IDs.
- The result screen has no button to retry a failed claim.
- One full `pytest` run had 9 failures; the failing file passed alone and the next full run passed all 240. The cause was not found.
