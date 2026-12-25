# 11: Trace each claim

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Each claim has one OpenTelemetry trace showing the time and cost of every step. If the schedule slips, drop the dashboard but keep the traces.

**Blocked by:** 08 (Re-check disputed lines with Opus); 09 (Flag reused photos)

**Status:** ready-for-agent

- [ ] One trace follows a claim through the API, worker, detector service and Claude calls
- [ ] Claude steps record model, tokens and cost
- [ ] Reviewer waiting time can be separated from processing time
- [ ] Retries are visible
- [ ] Traces contain no photos or bill text
- [ ] Docker Compose includes a viewer for the traces
