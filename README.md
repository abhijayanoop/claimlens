# ClaimLens

Assesses vehicle damage claims by checking a repair bill against photos of the damage.
Claude Sonnet 5.6 reads the bill. Damage detection, line checking and the reused-photo check are fakes for now, so the findings are made up: any readable bill that adds up and is within the limit is approved.

## Run it

Reading bills needs a Claude API key, and costs money.

```sh
export ANTHROPIC_API_KEY=...
docker compose up --build --wait
```

The API is at http://127.0.0.1:8000/docs and the Temporal UI at http://127.0.0.1:8233. Both listen on localhost only.

```sh
curl -H "Idempotency-Key: my-first-claim" -F photos=@photo.jpg -F bill=@bill.pdf http://127.0.0.1:8000/claims
curl http://127.0.0.1:8000/claims/<id>
```

Send 1 to 10 photos (JPEG or PNG) and one bill (PDF, JPEG or PNG), up to 10 MB each (7 MB for a bill photo). Repeating a request with the same key returns the same claim.

## Bill reading and cost

A field Sonnet can't read is `null` and sends the claim to review. So does a bill that doesn't add up. Instructions written on a bill change nothing: the model only returns the bill's fields, and code decides.

Claude calls are limited to $2 a day (`CLAUDE_DAILY_BUDGET_USD`). Each call sets aside the most it could cost before it is sent, then records the real cost, shown per model in the claim's `claude_costs`. A call that got no answer may still be billed, so it stays at that worst case. When the budget is reached, claims wait in `assessing`, looking again every 10 minutes; it resets at midnight UTC.

If Sonnet 5.6 declines a bill, Claude Sonnet 5 reads it (Anthropic's server-side fallback, same price).

## When a claim can't be assessed

A claim with no car in any photo, or nothing readable on the bill, is `refused` and says why in `refusal_reasons`; upload again as a new claim.

A step that hits a technical fault is retried with backoff for up to an hour. After that the claim is `failed`, and an operator can retry it:

```sh
curl -X POST http://127.0.0.1:8000/claims/<id>/retry
```

A killed worker loses nothing. Its unfinished step is redone after a two-minute timeout.

## Review a claim

A claim the system can't approve waits in review until a reviewer decides it. To see that with a bill it would approve, start with a limit below its total, here ₹10,000: `APPROVAL_LIMIT_PAISE=1000000 docker compose up --build --wait`.

```sh
curl http://127.0.0.1:8000/review-queue
curl -X PUT --json '{"finding": "unexplained"}' http://127.0.0.1:8000/claims/<id>/findings/2/correction
curl --json '{"value": "rejected", "reason": "Line 2 was never damaged."}' http://127.0.0.1:8000/claims/<id>/decision
```

Tables are created only once, so after pulling a change to `schema.sql` run `docker compose down -v` first. This deletes all local claims.

## Test it

Needs [uv](https://docs.astral.sh/uv/) and a running Docker.

```sh
uv run pytest
uv run mypy
uv run ruff check
```
