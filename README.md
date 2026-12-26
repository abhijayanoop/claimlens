# ClaimLens

Assesses vehicle damage claims by checking a repair bill against photos of the damage.
Claude Sonnet 5.6 reads the bill and checks each line against the photos, Claude Opus 5.6 takes a second look at disputed lines, and two [trained](#train-the-detectors) detectors find car parts and damage in them. A photo already used in another claim [sends the claim to review](#reused-photos).

## Run it

Reading bills and checking lines need a Claude API key, and costs money. The detectors need their weights in `weights/`, which are not in Git, so [train them](#train-the-detectors) first. The reused-photo check also needs DINOv2 there:

```sh
uv run --group detector hf download facebook/dinov2-small --revision ed25f3a31f01632728cabb09d1542f84ab7b0056 --local-dir weights/dinov2 --exclude pytorch_model.bin
export ANTHROPIC_API_KEY=...
docker compose up --build --wait
```

In Docker the detectors run on the CPU. The first build downloads torch, so it takes a while.

The app is at http://127.0.0.1:8000, the API docs at http://127.0.0.1:8000/docs, the Temporal UI at http://127.0.0.1:8233 and the [traces](#traces) at http://127.0.0.1:16686. All listen on localhost only.

```sh
curl -H "Idempotency-Key: my-first-claim" -F photos=@photo.jpg -F bill=@bill.pdf http://127.0.0.1:8000/claims
curl http://127.0.0.1:8000/claims/<id>
```

Send 1 to 10 photos (JPEG or PNG) and one bill (PDF, JPEG or PNG), up to 10 MB each (7 MB for a bill photo). Repeating a request with the same key returns the same claim.

## Screens

Three React screens at http://127.0.0.1:8000: submit a claim, see its result, and work the review queue. The result screen follows the claim's state. Select a bill line to outline the photo area behind it, or to name its linked line. A claim in review can be corrected and decided there.

Without Docker, the API serves them once `npm ci && npm run build` has run in `web/`.

## Bill reading and cost

A field Sonnet can't read is `null` and sends the claim to review. So does a bill that doesn't add up. Instructions written on a bill change nothing: the model only returns the bill's fields, and code decides.

Claude calls are limited to $2 a day (`CLAUDE_DAILY_BUDGET_USD`). Each call sets aside the most it could cost before it is sent, then records the real cost, shown per model in the claim's `claude_costs`. A call that got no answer may still be billed, so it stays at that worst case. When the budget is reached, claims wait in `assessing`, looking again every 10 minutes; it resets at midnight UTC.

If Sonnet 5.6 declines a call, Claude Sonnet 5 answers it, and Claude Opus 5.5 answers for Opus 5.6 (Anthropic's server-side fallback, same price).

## Findings

Every bill line gets one finding: `supported`, `linked`, `unsupported` or `unexplained`.

- For each line, Sonnet says which part it names, what work it charges for, and whether the photos show that part damaged. It is not told what the detectors found.
- A line that names a part gets a finding when the detectors agree with Sonnet: damaged with `supported`, undamaged with `unsupported`, not found with `unexplained`. Otherwise, or if Sonnet can't tell, the line is `disputed`.
- Paint, labour and fittings are `linked` to a supported line that replaces or repairs the same part, using a fixed table in `findings.py`. Glass, lights, wheels and number plates take no paint.
- A line that names no part, such as a general "labour charges", is `unexplained`. So is a charge that is neither the part nor work in the table.
- Paint, labour or fittings with no line replacing or repairing the part are judged on the photos like any part line.
- The detectors don't tell left from right, so damage on one side can support a line for the other. Repeated charges are not flagged.

Claude Opus 5.6 looks once more at the disputed lines, in one call, but only if the claim could be approved were they all supported. It is told the lines and their parts, not what Sonnet or the detectors said. Its verdict replaces the finding and settles the line, unless it says `unclear` or cites no photo area. Paint, labour and fittings are then linked again. A line Opus looked at or changed keeps the earlier finding in `before_opus`. Set `OPUS_RECHECK=off` to skip the re-check.

A line still disputed, unsupported or unexplained sends the claim to review.

## Parts and damage

A claim's `detections` lists what was found, each with a confidence and an `area`: the photo, and a box as fractions of its width and height, with the photo turned upright. `part_statuses` says for each of the 21 parts whether it is `damaged`, `undamaged` or `not found`, and `model_version` names the weights used.

| Setting | Default | Meaning |
|---|---|---|
| `DAMAGE_CONFIDENCE` | 0.35 | Damage below this is dropped |
| `PART_CONFIDENCE` | 0.5 | Parts below this are dropped |
| `PART_OVERLAP` | 0.5 | Share of a damage box that must be on a part to count for it |

## Reused photos

A photo already in another claim sends the claim to review. Claims that were refused don't count; claims in any other state do. A photo repeated within one claim is counted once and is not a reuse.

The check runs in order: the same file (by hash), then the 20 photos of other claims that DINOv2 finds most alike, then SIFT keypoint matching to confirm one. The claim's `reused_photos` pairs each reused photo with the original, and `GET /photos/<photo_id>` serves either.

| Setting | Default | Meaning |
|---|---|---|
| `PHOTO_SIMILARITY` | 0.4 | DINOv2 similarity that puts a photo on the shortlist |
| `PHOTO_KEYPOINTS` | 15 | Fewest keypoints that must line up |
| `PHOTO_KEYPOINT_SHARE` | 0.1 | Share of keypoints that must line up, of the photo with fewer |
| `PHOTO_KEYPOINT_CHECK` | on | `off` lets the shortlist decide alone, for the evaluation; raise `PHOTO_SIMILARITY` with it |

The defaults come from 150 dataset photos, each edited six ways (recompressed, resized, cropped): an edited copy lined up at least 0.12 of its keypoints. Against the 10 most similar photos of each, the highest share between different cars was 0.09. Those cars stood in front of the same yard posters, with over 80 points in common, which is why a count alone is not enough. Only two pairs scored higher, and they are the same shot.

Limits: mirrored copies are not caught, and only the 20 most alike photos are compared, so in a large history a heavily cropped copy can be missed. Two shots of one car from almost the same spot can be flagged.

## When a claim can't be assessed

A claim with no car part found in any photo, or nothing readable on the bill, is `refused` and says why in `refusal_reasons`; upload again as a new claim.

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

## Traces

Each claim has one OpenTelemetry trace, from its submission through the worker, the detector service and the Claude calls to the reviewer's decision. In Jaeger at http://127.0.0.1:16686, search by the tag `claim.id=<id>`.

- `RunActivity:<step>` is one attempt at a step, with its `attempt` number. A retry is another span, and a failed one is marked as an error. An attempt cut off by a killed worker is never sent, so only the next one shows, numbered 2 or higher.
- A step that calls Claude records the model, input and output tokens and `claimlens.cost_usd`. A call that got no answer shows the most it could have cost.
- `waiting for reviewer` covers the time from review to decision. Take it out of the total to get processing time.

Traces hold no photos, bill text or decision reasons. Error messages and stack traces can quote them, so only the error's type is kept. Polling a claim is not traced. Jaeger keeps traces in memory, so restarting it loses them.

Without Docker, set `OTEL_EXPORTER_OTLP_ENDPOINT` to send traces to a collector; unset, none are sent.

## Train the detectors

Two RT-DETRv2-R18 detectors, one for damage and one for car parts, trained on the MIT-licensed [Car Parts and Damages](https://huggingface.co/datasets/DrBimmer/car-parts-and-damage-dataset) dataset by DrBimmer. Needs Windows with an NVIDIA GPU (measured on an 8 GB RTX 5050).

```sh
uv run --group train python training/train.py
```

This downloads the dataset to `datasets/`, writes weights to `weights/` (neither is in Git), and writes the split and scores to `training/results/`. The seed is fixed (`--seed`), so the split and the order of training repeat; GPU arithmetic is not exactly deterministic, so scores can differ slightly, and a resumed run is not identical to an uninterrupted one. A killed run carries on from its last finished epoch when the command is repeated; if the damage detector had already finished, add `--only parts`.

Photos are split 70/15/15 across both label sets together, so each detector's own share differs: damage is 588/113/113 photos, parts 680/159/159. (441 photos are in both label sets.) Shots that look alike (DINOv2 similarity of 0.86 or more) stay in the same split. This does not catch one car photographed from very different angles.

### Detector results

Measured on test photos used for neither training nor choosing the checkpoint.

| Detector | Test photos | mAP@50 | mAP@50-95 |
|---|---|---|---|
| Damage | 113 | 0.128 | 0.069 |
| Parts | 159 | 0.898 | 0.691 |

The damage detector is weak. It finds large damage such as missing and broken parts far better than surface marks, and misses nearly all flaking, corrosion and cracks. A part it reports as undamaged may well be damaged.

The app asks an easier question: is this part damaged? On the 113 damage test photos, with parts from the parts detector, a damage confidence of 0.35 catches 81% of damaged parts, and 67% of the parts it calls damaged are damaged by the labels. Parts the parts detector misses are not counted.

```
uv run --group train python training/damaged_parts.py weights/damage --split test --cutoff 0.35
```

<details>
<summary>Per class</summary>

| Damage class | mAP@50 | mAP@50-95 |
|---|---|---|
| Missing part | 0.431 | 0.258 |
| Broken part | 0.235 | 0.132 |
| Dent | 0.142 | 0.061 |
| Scratch | 0.083 | 0.036 |
| Paint chip | 0.056 | 0.018 |
| Cracked | 0.045 | 0.031 |
| Corrosion | 0.032 | 0.016 |
| Flaking | 0.002 | 0.001 |

| Parts class | mAP@50 | mAP@50-95 |
|---|---|---|
| Windshield | 0.988 | 0.893 |
| Front-door | 0.983 | 0.861 |
| Front-wheel | 0.982 | 0.856 |
| Back-wheel | 0.981 | 0.779 |
| Hood | 0.981 | 0.890 |
| Back-windshield | 0.976 | 0.845 |
| Front-bumper | 0.975 | 0.800 |
| Back-door | 0.961 | 0.803 |
| Fender | 0.942 | 0.778 |
| Rocker-panel | 0.938 | 0.699 |
| Back-window | 0.929 | 0.654 |
| Headlight | 0.925 | 0.733 |
| Mirror | 0.902 | 0.544 |
| Roof | 0.889 | 0.518 |
| Front-window | 0.882 | 0.594 |
| Tail-light | 0.817 | 0.538 |
| Grille | 0.790 | 0.547 |
| Quarter-panel | 0.771 | 0.458 |
| License-plate | 0.755 | 0.592 |
| Trunk | 0.753 | 0.540 |
| Back-bumper | 0.736 | 0.591 |

</details>

## Test it

Needs [uv](https://docs.astral.sh/uv/) and a running Docker.

```sh
uv run pytest
uv run mypy
uv run --group train mypy training  # the training script
uv run ruff check
cd web && npm ci && npm test && npm run build  # the screens; needs Node 22 or newer
```
