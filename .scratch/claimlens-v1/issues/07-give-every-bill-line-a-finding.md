# 07: Give every bill line a finding

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Every bill line gets exactly one finding (supported, linked, unsupported or unexplained) with the photo area or linked line behind it. Clean claims are now approved on real evidence.

**Blocked by:** 04 (Read real bills with Sonnet, within a daily budget); 06 (Show detected damage on a claim)

**Status:** resolved

- [x] Sonnet checks each visible-part line against the photos and returns supported, unsupported, unexplained or unclear, with a photo area
- [x] If Sonnet and the detector agree, that is the finding; a part the detector did not find agrees with unexplained
- [x] If they disagree, or Sonnet says unclear, the line is marked disputed and, until ticket 08, sends the claim to review
- [x] Linked lines come only from a fixed table and must name a supported line on the same bill
- [x] A line outside the table with no visible part is unexplained
- [x] Any unsupported or unexplained line sends the claim to review
- [x] A claim is approved only if every rule in ADR-0001 holds
- [x] The agreement rules and link table have direct tests covering every combination

## Comments

- Never run against the real API. Tests replace only Anthropic's HTTP endpoint, so how well Sonnet names parts, judges photos and places boxes is unmeasured.
- One Sonnet call checks all the lines of a claim. Sonnet returns part, kind of work, verdict and area per line; `findings.py` makes the findings.
- A disputed line keeps Sonnet's verdict (`unexplained` if unclear) and has `disputed: true`. A verdict of supported or unsupported with no usable photo area counts as unclear.
- A general labour or paint line that names no part is `unexplained`, so bills with one always go to review.
- The part list has no left or right, so damage on one side supports a line for the other.
- For ticket 08: replace the disputed lines' checks with Opus's answers and run `judge` again, so links follow. `check_lines` returns only findings now, so it must also return the checks. An unclear disputed line can leave its paint line `unexplained` until then, which must not count as "something else" that skips Opus.
- `bill_lines` has a new column: run `docker compose down -v` once.
