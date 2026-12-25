# 04: Read real bills with Sonnet, within a daily budget

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** A real bill (PDF or photo) is turned into bill lines, tax, discount and printed total by Sonnet 5.6. Unreadable fields are marked, never guessed. A daily Claude budget stops runaway spending.

**Blocked by:** 02 (Review and decide a claim); 03 (Refuse, fail, retry and survive a crash)

**Status:** ready-for-agent

- [ ] Each line has a description and amount, or is explicitly marked unreadable
- [ ] Any unreadable field, or lines plus tax minus discount not matching the printed total, sends the claim to review
- [ ] A total above the configured limit (₹50,000) sends the claim to review; exactly ₹50,000 does not
- [ ] Tax and discount rows count towards the arithmetic and are not bill lines
- [ ] Each call reserves its maximum cost before it is sent, then records the real cost; parallel claims can't overspend together
- [ ] When the budget is reached, claims wait in `assessing` until the next day and then continue
- [ ] Instructions hidden in the bill text have no effect on the decision
- [ ] Cost is recorded per claim and per model
