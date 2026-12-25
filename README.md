# ClaimLens

Assesses vehicle damage claims by checking a repair bill against photos of the damage.
Bill reading, damage detection, line checking and the reused-photo check are fakes for now, so every claim gets the same sample findings.

## Run it

```sh
docker compose up --build --wait
```

The API is at http://127.0.0.1:8000/docs and the Temporal UI at http://127.0.0.1:8233. Both listen on localhost only.

```sh
curl -H "Idempotency-Key: my-first-claim" -F photos=@photo.jpg -F bill=@bill.pdf http://127.0.0.1:8000/claims
curl http://127.0.0.1:8000/claims/<id>
```

Send 1 to 10 photos (JPEG or PNG) and one bill (PDF, JPEG or PNG), up to 10 MB each. Repeating a request with the same key returns the same claim.

## Test it

Needs [uv](https://docs.astral.sh/uv/) and a running Docker.

```sh
uv run pytest
uv run mypy
uv run ruff check
```
