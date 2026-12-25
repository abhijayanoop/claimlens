# 08: Re-check disputed lines with Opus

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Opus 5.6 looks once at each disputed line. A line it can settle no longer needs a reviewer.

**Blocked by:** 07 (Give every bill line a finding)

**Status:** ready-for-agent

- [ ] Only disputed lines are sent, once each
- [ ] Opus is skipped when anything else already sends the claim to review
- [ ] A finding without a cited photo area is treated as unclear
- [ ] Supported lets the claim still be approved; unsupported, unexplained or unclear sends it to review
- [ ] The finding before and after Opus is stored, so its effect can be measured
- [ ] Opus calls count towards the daily budget
- [ ] Opus can be switched off by config, so the evaluation can compare both
