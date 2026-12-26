# 06: Show detected damage on a claim

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** The detector service replaces the fake detector. A claim shows which parts and damage were found in each photo, and where.

**Blocked by:** 01 (Submit a claim and get an automatic approval); 03 (Refuse, fail, retry and survive a crash); 05 (Train the damage and parts detectors)

**Status:** ready-for-agent

Starting values, measured after ticket 05 with `training/damaged_parts.py`: damage confidence 0.35, part confidence 0.5, and a damage box counts toward a part when at least half of the box lies on it (`lies_on` in `training/dataset.py`). On the 113 damage test photos this catches 81% of damaged parts, and 67% of "damaged" calls are right. Retraining damage as one class, also from the parts weights, did not beat the 8-type detector, so `weights/damage` stays.

- [ ] The detector service runs in Docker Compose and returns parts and damage with confidence and photo area
- [ ] Damage is matched to a part by overlap; each part is reported as damaged, undamaged or not found
- [ ] Confidence and overlap cut-offs are config values
- [ ] No part found in any photo counts as no car, so the claim is refused
- [ ] The service falls back to CPU when no GPU is available
- [ ] Results record which model version produced them
