# 13: Evaluate and tune

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** One command runs a set of claims through the real system and reports every README metric. Cut-offs are chosen on the 20 tuning claims, then frozen.

**Blocked by:** 08 (Re-check disputed lines with Opus); 09 (Flag reused photos); 11 (Trace each claim); 12 (Build and label the evaluation set)

**Status:** ready-for-agent

- [ ] Reports finding accuracy, and precision and recall per finding
- [ ] Reports wrong automatic approvals as the headline number
- [ ] Reports reused-photo precision and recall, with and without keypoint matching
- [ ] Reports how often Opus was called and how often it changed the finding
- [ ] Reports p95 latency without reviewer time, and cost per claim with and without Opus
- [ ] Each run starts from a clean claim history, so earlier runs don't cause photo matches
- [ ] Failed claims are reported, not silently dropped
- [ ] The command refuses to run the locked claims unless asked explicitly
- [ ] Chosen cut-offs are committed before ticket 14 starts
