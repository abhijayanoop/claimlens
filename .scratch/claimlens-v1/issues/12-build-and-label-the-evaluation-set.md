# 12: Build and label the evaluation set

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** 60 dummy claims with about 300 bill lines, whose correct answers are fixed before the system sees them: 20 for tuning and 40 locked. An agent may build the bill generator, but **a person must label every line, and Claude must not**.

**Blocked by:** 05 (Train the damage and parts detectors)

**Status:** ready-for-human

- [ ] Photos come only from the detector test splits or staged photos
- [ ] Bills are dummies, rendered as PDFs and phone-style photos
- [ ] About 20 claims are clean and 40 have one planted problem: undamaged part billed, unexplained charge, wrong arithmetic, reused photo or unreadable bill
- [ ] Every line has a hand-labelled finding, and every claim an expected route: approved, in review or refused
- [ ] Both splits contain clean claims and every kind of problem
- [ ] No car appears in both the tuning and locked claims, except for planted photo reuse kept within one split
- [ ] The locked labels are committed before the first evaluation run
