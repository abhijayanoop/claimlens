# 10: Submit, result and review screens

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Three plain React screens cover the whole flow: submit a claim, see its result, and work the review queue. If the schedule slips, cut the submit screen first.

**Blocked by:** 07 (Give every bill line a finding); 09 (Flag reused photos)

**Status:** ready-for-agent

- [ ] The submit screen uploads photos and a bill, and shows upload errors
- [ ] The result screen updates as the claim state changes
- [ ] Selecting a bill line highlights the photo area behind it, or names its linked line
- [ ] Reused photos appear beside the originals
- [ ] A reviewer can correct findings and decide with a reason, and is told if someone else already decided
- [ ] Screens work by keyboard, and findings are not shown by colour alone
- [ ] Bill text is always displayed as plain text
