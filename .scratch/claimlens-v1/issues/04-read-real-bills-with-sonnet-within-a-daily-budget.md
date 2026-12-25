# 04: Read real bills with Sonnet, within a daily budget

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** A real bill (PDF or photo) is turned into bill lines, tax, discount and printed total by Sonnet 5.6. Unreadable fields are marked, never guessed. A daily Claude budget stops runaway spending.

**Blocked by:** 02 (Review and decide a claim); 03 (Refuse, fail, retry and survive a crash)

**Status:** resolved

- [x] Each line has a description and amount, or is explicitly marked unreadable
- [x] Any unreadable field, or lines plus tax minus discount not matching the printed total, sends the claim to review
- [x] A total above the configured limit (₹50,000) sends the claim to review; exactly ₹50,000 does not
- [x] Tax and discount rows count towards the arithmetic and are not bill lines
- [x] Each call reserves its maximum cost before it is sent, then records the real cost; parallel claims can't overspend together
- [x] When the budget is reached, claims wait in `assessing` until the next day and then continue
- [x] Instructions hidden in the bill text have no effect on the decision
- [x] Cost is recorded per claim and per model


## Comments

- Never run against the real API: there was no key. Tests replace only Anthropic's HTTP endpoint. Read one real PDF and one photo before relying on it.
- "Instructions have no effect" rests on the model returning only bill fields and code deciding. Whether Sonnet transcribes a hostile bill faithfully is for ticket 13.
- Sonnet 5 is the server-side fallback if Sonnet 5.6 declines a bill.
- A call with no answer keeps its worst-case cost, which also shows in `claude_costs`. Many timeouts in a row can use up the day's budget, and the claim then waits instead of becoming `failed`.
- For tickets 07 and 08: reuse `SonnetBillReader._call` for the other Claude calls, and give their workflow steps the same budget wait as `_read_bill`.
- A bill photo over 8000 px on a side is rejected by Claude and the claim fails.
