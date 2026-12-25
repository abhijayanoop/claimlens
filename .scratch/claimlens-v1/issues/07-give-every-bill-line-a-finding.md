# 07: Give every bill line a finding

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Every bill line gets exactly one finding (supported, linked, unsupported or unexplained) with the photo area or linked line behind it. Clean claims are now approved on real evidence.

**Blocked by:** 04 (Read real bills with Sonnet, within a daily budget); 06 (Show detected damage on a claim)

**Status:** ready-for-agent

- [ ] Sonnet checks each visible-part line against the photos and returns supported, unsupported, unexplained or unclear, with a photo area
- [ ] If Sonnet and the detector agree, that is the finding; a part the detector did not find agrees with unexplained
- [ ] If they disagree, or Sonnet says unclear, the line is marked disputed and, until ticket 08, sends the claim to review
- [ ] Linked lines come only from a fixed table and must name a supported line on the same bill
- [ ] A line outside the table with no visible part is unexplained
- [ ] Any unsupported or unexplained line sends the claim to review
- [ ] A claim is approved only if every rule in ADR-0001 holds
- [ ] The agreement rules and link table have direct tests covering every combination
