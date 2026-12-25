# 01: Submit a claim and get an automatic approval

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** One command starts the whole system locally. A claimant submits photos and a bill, gets a claim ID straight away, and can watch the claim go from `submitted` through `assessing` to `decided` (approved by the system). Bill reading, detection, line checking and the photo check are fakes behind the same interfaces the real ones will use.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Docker Compose starts the API, worker, PostgreSQL with pgvector, and Temporal, listening on localhost only
- [x] Submitting returns a claim ID without waiting for the assessment
- [x] Repeating a submission with the same idempotency key returns the same claim and starts no second workflow
- [x] If the process dies after saving but before starting the workflow, repeating the submission starts it
- [x] Uploads with a wrong type, size or count are turned away with a clear message
- [x] Getting a claim returns its state, findings, evidence, and decision with who made it and why
- [x] Money is stored as whole paise
- [x] HTTP-level tests run against real PostgreSQL, a Temporal test server and fake models; later tickets reuse this setup
- [x] Datasets, weights and uploads are ignored by Git
