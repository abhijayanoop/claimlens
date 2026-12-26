# 11: Trace each claim

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Each claim has one OpenTelemetry trace showing the time and cost of every step. If the schedule slips, drop the dashboard but keep the traces.

**Blocked by:** 08 (Re-check disputed lines with Opus); 09 (Flag reused photos)

**Status:** resolved

- [x] One trace follows a claim through the API, worker, detector service and Claude calls
- [x] Claude steps record model, tokens and cost
- [x] Reviewer waiting time can be separated from processing time
- [x] Retries are visible
- [x] Traces contain no photos or bill text
- [x] Docker Compose includes a viewer for the traces

## Comments

- In Jaeger at http://127.0.0.1:16686, search by the tag `claim.id=<id>`. Traces are held in memory.
- Checked in Compose without an API key: one trace across API, worker, detector and the Claude count call, with numbered retries and no bill text or error messages in it. A successful Claude call and a reviewer decision were seen only in tests, with a fake Anthropic API. The Jaeger screens were not looked at; the traces were read through its API.
- An attempt cut off by a killed worker is never exported; only the next one shows.
