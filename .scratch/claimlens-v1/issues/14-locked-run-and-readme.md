# 14: Locked run and README

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** The 40 locked claims are run with frozen settings, and the README presents the results honestly to a recruiter.

**Blocked by:** 13 (Evaluate and tune)

**Status:** ready-for-agent

- [ ] Settings are not changed after seeing the locked results; any rerun is disclosed with its reason
- [ ] The README shows every metric from ticket 13 plus both detectors' mAP
- [ ] It states the set's size, that bills are synthetic, and the known limits
- [ ] It explains the architecture, the claim lifecycle and why only a reviewer may reject
- [ ] It credits the dataset and its licence
- [ ] The ₹50,000 rule is checked against the current IRDAI regulation, or described only as a config value
- [ ] The start command works from a fresh clone, with clear steps for getting the weights
- [ ] The later list is included
