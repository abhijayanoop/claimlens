# ClaimLens v1

Status: ready-for-agent
Deadline: 2027-01-07

Terms are defined in `GLOSSARY.md`. The approve/reject rule is ADR-0001. Items marked **(assumed)** were filled in while writing and were not discussed.

## Problem Statement

Checking a repair bill against damage photos is slow, and mistakes are costly: charges for undamaged parts, charges nobody can explain, and photos reused from another claim. A tool that simply asks an LLM "is this claim OK?" can't show its evidence, survive a crash or say how often it is wrong.

## Solution

A claimant submits photos and a repair bill. ClaimLens gives every bill line a finding with evidence, approves clear claims, and pauses everything else for a reviewer with a recommendation. It never rejects a claim itself. It runs locally with Docker Compose and publishes measured accuracy, latency and cost.

## User Stories

Claimant
1. As a claimant, I want to submit photos and one bill together, so that I make a single request.
2. As a claimant, I want an immediate claim ID, so that I don't wait for the assessment.
3. As a claimant, I want a retried submission not to create a second claim, so that a bad connection does no harm.
4. As a claimant, I want to see the claim state, so that I know what is happening.
5. As a claimant, I want a refused claim to say what was unusable, so that I can upload again.
6. As a claimant, I want a clear claim approved without waiting for a person.
7. As a claimant, I want never to be rejected by a machine.

Reviewer
8. As a reviewer, I want a queue of claims in review with the reasons, so that I know why each needs me.
9. As a reviewer, I want each bill line's finding beside the photo area behind it, so that I can check it quickly.
10. As a reviewer, I want a linked line to name the line it depends on.
11. As a reviewer, I want a reused photo shown beside the original.
12. As a reviewer, I want unreadable bill fields marked and never guessed.
13. As a reviewer, I want to correct a finding while the original is kept.
14. As a reviewer, I want to approve or reject with a required reason.
15. As a reviewer, I want a second decision on the same claim to be refused, so that decisions are final.

Operator
16. As an operator, I want a claim to continue after a worker is killed, with no finished step repeated.
17. As an operator, I want a claim in review to wait indefinitely.
18. As an operator, I want outages retried, then the claim marked failed and retryable.
19. As an operator, I want a daily Claude budget that stops new calls, so that a bug can't run up a bill.
20. As an operator, I want one trace per claim, with time and cost per step.

Recruiter
21. As a recruiter, I want to start the system with one command and seeded sample claims.
22. As a recruiter, I want measured results and known limits in the README.

## Implementation Decisions

### Lifecycle

- `submitted → assessing → decided`
- `assessing → in_review → decided`
- `assessing → refused`
- `assessing → failed`, and an operator retry returns it to `assessing`
- `decided` and `refused` are final. A decision is `approved` or `rejected`, with who made it and why.

### Assessment order

1. Read the bill, detect parts and damage, and check for reused photos, in parallel.
2. Refuse the claim if no photo shows a car, or nothing on the bill is readable.
3. Give every bill line a finding.
4. Re-check disputed lines with Opus, but only if nothing else already sends the claim to review.
5. Approve, or move to `in_review` with a recommendation.

### Automatic approval

All of these must hold. Otherwise the claim goes to review:
- every line is supported or linked
- no photo is reused
- every field is readable, and lines plus tax minus discount equal the printed total
- the total is at most ₹50,000

₹50,000 matches the amount above which IRDAI's surveyor rules call for a licensed surveyor on motor claims. Confirm it against the current regulation before quoting it in the README. It is a config value.

Tax and discount rows count towards the arithmetic and are not bill lines **(assumed)**.

### Findings

- Two sources judge each line that names a visible part:
  - **Detector:** the part is found with damage overlapping it, found without damage, or not found.
  - **Sonnet:** supported, unsupported, unexplained or unclear, with a photo area.
- If they agree, that is the finding. "Not found" agrees with "unexplained".
- If they disagree, or Sonnet says unclear, the line is disputed.
- Opus sees only the disputed lines, once each, and must cite a photo area. If it is still unclear, the claim goes to review.
- Linked lines come from a small fixed table (part → usual labour, paint and fittings), and need a supported line in the same bill. Claude never invents a link.
- Code makes the decision; models only return structured data. Bill text is untrusted input, so writing "approve this claim" on a bill must have no effect.

### Reused photos

- Exact file hash, then a DINOv2 shortlist through pgvector, then OpenCV keypoint matching to confirm.
- Compared with photos from every other claim except refused ones. Repeated photos within a claim are counted once.
- A claim's photos are saved before it is checked, so two claims submitted together can't both miss the match.

### Detector

- **Data:** [Car Parts and Damages](https://huggingface.co/datasets/DrBimmer/car-parts-and-damage-dataset), MIT licence. 814 images carry 8 damage types and 998 carry 21 parts.
- **The dataset's two folders are swapped.** Part labels are under "Car damages dataset" and damage labels under "Car parts dataset". Check class names on load.
- The two label sets share only some images (441 photos are in both, byte for byte), so train **two RT-DETRv2-R18 detectors** with one script: damage and parts. Polygons are converted to boxes.
- Split 70/15/15 **(assumed)**, keeping near-duplicate shots of one car in the same split.
- Pick checkpoints on validation. Use the test split only for final numbers.
- Images and weights stay out of Git. The README credits the dataset.
- **Rejected:** VehiDE is larger, but sampled photos carry staff names or emails, plates and dates, which breaks the no-real-customer-data rule. CarDD needs consent.
- **Training on the local RTX 5050 (8 GB):** measured on 2026-12-25 with 160 of the damage photos at 640×640 in mixed precision. Batch 8 ran at 19.1 images/s using 3.8 GB; batch 16 ran at 22.2 images/s using 7.1 GB. Use batch 8: batch 16 is barely faster and nearly fills the card. At that speed, 100 epochs of both detectors (about 1,270 training images) take roughly 2 hours, before validation and augmentation. This measured speed, not accuracy.

### Services and data

- FastAPI, a Temporal worker, a detector service, PostgreSQL with pgvector, Temporal and a small React app, all in Docker Compose. The detectors and DINOv2 run in the detector service.
- API operations: submit a claim, get a claim with findings and evidence, list the review queue, correct a finding, decide a claim, retry a failed claim.
- Submission takes an idempotency key. The claim ID is the workflow ID, so starting it twice is harmless. If the process dies between saving and starting, repeating the submission starts the workflow.
- PostgreSQL holds the business record and Temporal holds progress. Every step can safely run twice.
- Money is stored as whole paise.
- Uploads are checked for type, size and count. There is no login in v1, so services listen on localhost only.

### Claude usage

- Sonnet 5.6 reads the bill and checks lines. Opus 5.6 handles disputed lines only.
- Each call reserves its maximum cost against the daily budget before it is sent, then records the real cost. This stops parallel claims overspending together.
- Budget reached: the claim waits in `assessing` until the next day. Outage: retry with backoff for up to an hour, then `failed`. Neither goes to a reviewer.
- The default budget is $2 a day **(assumed)**.

### Thresholds

The detector confidence, part-damage overlap and photo-match cut-offs are chosen on the 20 tuning claims, then frozen before the locked run.

## Testing Decisions

- **One main seam: the HTTP API**, with real PostgreSQL, a Temporal test server and fake models. Tests submit a claim and assert on what the API returns, not on internals.
- Required cases: every state change, each reason for review, killing a worker mid-claim, repeated submission, two decisions at once, budget reached, outage then retry, and instructions hidden in bill text.
- Small direct tests for the arithmetic, the link table and the agreement rules.
- Models are measured by the evaluation, not by unit tests.
- The repo has no code yet, so there are no existing tests to follow.

### Evaluation

- 60 claims, about 300 bill lines: 20 for tuning, 40 locked.
- Photos come from the detector test splits plus any staged ones. Bills are dummies, rendered as PDFs and phone-style photos.
- About 20 clean claims and 40 with one planted problem: undamaged part billed, unexplained charge, wrong arithmetic, reused photo or unreadable bill.
- Findings and expected routes are labelled by hand before the system runs. Claude never labels.
- Reported in the README:
  - mAP@50 and mAP@50-95 for each detector
  - finding accuracy, with precision and recall per finding
  - **wrong automatic approvals** (the headline number)
  - reused-photo precision and recall, with and without keypoint matching
  - how often Opus was called, and how often it changed the finding
  - p95 latency without reviewer time, and cost per claim with and without Opus
- State the set's size and that its bills are synthetic. Expect a modest damage mAP: the dataset is small and many scratches are tiny.

## Schedule

| Dates | Work |
|---|---|
| Dec 26-28 | API, database, workflow, review pause and all states, with fake models |
| Dec 29-30 | Bill reading, findings, link table, Opus re-check, budget |
| Dec 31-Jan 2 | Train and serve both detectors (hard stop Jan 2) |
| Jan 3 | Reused-photo check |
| Jan 4 | Build and label the evaluation set |
| Jan 5 | React screens and traces |
| Jan 6 | Tune, freeze, locked run, README |
| Jan 7 | Recording and buffer |

Cut in this order if late: React submit screen, trace dashboard, evaluation set to 40 claims, fine-tuned detectors (use a pretrained one). Never cut the review pause, crash recovery, line evidence or the locked evaluation.

**Demo:** a 60-90 second local recording showing an automatic approval, a reused photo, and a claim that pauses for review, survives a killed worker and finishes.

## Out of Scope (later)

- Hosted public demo
- User accounts and multi-tenancy
- Appeals and resubmissions
- Repair price estimation
- Fraud scoring beyond reused photos, including the same damage shot from new angles
- Video
- Retraining pipeline
- Kubernetes
- Polished UI

## Further Notes

- The code repo is public. The dataset, weights and private photos are not in it.
