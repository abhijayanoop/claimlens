"""The HTTP API."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import uvicorn
from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry import trace
from pydantic import BaseModel, StringConstraints
from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

from claimlens.config import TASK_QUEUE, Settings, connect_temporal
from claimlens.models import DecisionValue, FindingValue
from claimlens.store import NewUpload, Store, UploadKind, WrongStateError, open_store
from claimlens.tracing import (
    context_of,
    current_trace_parent,
    record_reviewer_wait,
    setup_tracing,
    tracer,
)
from claimlens.workflow import AssessClaim

MAX_PHOTOS = 10
MAX_UPLOAD_MB = 10
# Claude takes images of up to 10 MB once base64 has made them a third bigger.
MAX_BILL_IMAGE_MB = 7
# Room for every allowed file plus 1 MB of form overhead. Stops a huge body filling the disk.
MAX_BODY_BYTES = ((MAX_PHOTOS + 1) * MAX_UPLOAD_MB + 1) * 1024 * 1024
PHOTO_SIGNATURES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}
BILL_SIGNATURES = {b"%PDF-": "application/pdf", **PHOTO_SIGNATURES}


class CorrectionRequest(BaseModel):
    finding: FindingValue
    linked_line_no: int | None = None


class DecisionRequest(BaseModel):
    value: DecisionValue
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


async def _read_upload(
    file: UploadFile, kind: UploadKind, name: str, signatures: dict[bytes, str], allowed: str
) -> NewUpload:
    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(413, f"{name} is larger than {MAX_UPLOAD_MB} MB.")
    # The type comes from the content, because the client's own label can be wrong.
    for signature, content_type in signatures.items():
        if data.startswith(signature):
            return NewUpload(kind, content_type, data)
    raise HTTPException(415, f"{name} must be a {allowed} file.")


def _recommendation(claim: dict[str, Any]) -> dict[str, Any] | None:
    return claim["recommendation"] and {
        "value": claim["recommendation"],
        "reasons": claim["review_reasons"],
    }


def create_app(
    store: Store, temporal: Client, task_queue: str = TASK_QUEUE, web_dir: Path | None = None
) -> FastAPI:
    # No span for each request: polling a claim would bury the claims' traces, which are made here.
    app = FastAPI(title="ClaimLens", telemetry={"tracing": False, "auto_configure": False})

    @app.exception_handler(WrongStateError)
    async def wrong_state(request: Request, error: WrongStateError) -> JSONResponse:
        if error.state is None:
            return JSONResponse({"detail": "No claim has this ID."}, 404)
        state, needed = (s.replace("_", " ") for s in (error.state, error.needed))
        return JSONResponse({"detail": f"This claim is {state}, not {needed}."}, 409)

    @asynccontextmanager
    async def claim_span(name: str, claim_id: UUID) -> AsyncIterator[str | None]:
        """A span in the claim's own trace, for a request made after its submission."""
        trace_parent = await store.trace_parent(claim_id)
        with tracer.start_as_current_span(
            name, context=context_of(trace_parent), attributes={"claim.id": str(claim_id)}
        ):
            yield trace_parent

    @app.post("/claims", status_code=202, max_body_size=MAX_BODY_BYTES)
    async def submit_claim(
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
        # Both are lists with defaults so that a wrong count gets our message.
        photos: Annotated[list[UploadFile], File()] = [],
        bill: Annotated[list[UploadFile], File()] = [],
    ) -> dict[str, Any]:
        # Looked up first, so that a repeated submission is traced with the one it repeats.
        earlier = await store.trace_parent_of_key(idempotency_key)
        with tracer.start_as_current_span("submit claim", context=context_of(earlier)):
            if not 1 <= len(photos) <= MAX_PHOTOS:
                raise HTTPException(422, f"Send between 1 and {MAX_PHOTOS} photos.")
            if len(bill) != 1:
                raise HTTPException(422, "Send exactly one bill.")
            uploads = [
                await _read_upload(photo, "photo", f"Photo {n}", PHOTO_SIGNATURES, "JPEG or PNG")
                for n, photo in enumerate(photos, start=1)
            ]
            bill_upload = await _read_upload(
                bill[0], "bill", "The bill", BILL_SIGNATURES, "PDF, JPEG or PNG"
            )
            is_image = bill_upload.content_type in PHOTO_SIGNATURES.values()
            if is_image and len(bill_upload.data) > MAX_BILL_IMAGE_MB * 1024 * 1024:
                raise HTTPException(413, f"A bill photo must be at most {MAX_BILL_IMAGE_MB} MB.")
            uploads.append(bill_upload)

            claim_id, state, trace_parent = await store.save_claim(
                idempotency_key, uploads, current_trace_parent()
            )
            trace.get_current_span().set_attribute("claim.id", str(claim_id))
            if state == "submitted":
                # A repeated submission starts the assessment in the first one's trace.
                with tracer.start_as_current_span(
                    "start assessment", context=context_of(trace_parent)
                ):
                    await _start_assessment(
                        claim_id,
                        WorkflowIDReusePolicy.REJECT_DUPLICATE,
                        "The claim is saved but its assessment could not start."
                        " Submit it again with the same Idempotency-Key.",
                    )
        return {"id": claim_id, "state": state}

    async def _start_assessment(
        claim_id: UUID,
        reuse: WorkflowIDReusePolicy,
        unavailable: str,
        # A repeated submission of a running claim is no error, and is not traced as one.
        conflict: WorkflowIDConflictPolicy = WorkflowIDConflictPolicy.USE_EXISTING,
    ) -> None:
        try:
            await temporal.start_workflow(
                AssessClaim.run,
                claim_id,
                id=str(claim_id),
                task_queue=task_queue,
                id_reuse_policy=reuse,
                id_conflict_policy=conflict,
                rpc_timeout=timedelta(seconds=10),
            )
        except WorkflowAlreadyStartedError:
            pass
        except RPCError as error:
            raise HTTPException(503, unavailable) from error

    @app.get("/claims/{claim_id}")
    async def get_claim(claim_id: UUID) -> dict[str, Any]:
        found = await store.claim(claim_id)
        if found is None:
            raise HTTPException(404, "No claim has this ID.")
        claim, lines = found
        photos = await store.uploads(claim_id, "photo")
        return {
            "id": claim["id"],
            "state": claim["state"],
            "submitted_at": claim["submitted_at"],
            "photos": [{"id": p.id, "content_type": p.content_type} for p in photos],
            "detections": claim["detections"],
            "reused_photos": claim["reused_photos"],
            "findings": [
                {
                    "line_no": line["line_no"],
                    "description": line["description"],
                    "amount_paise": line["amount_paise"],
                    "finding": line["finding"],
                    "disputed": line["disputed"],
                    "before_opus": line["before_opus"],
                    "evidence": {
                        "photo_area": line["photo_area"],
                        "linked_line_no": line["linked_line_no"],
                    },
                    "correction": line["corrected_finding"]
                    and {
                        "finding": line["corrected_finding"],
                        "linked_line_no": line["corrected_linked_line_no"],
                    },
                }
                for line in lines
            ],
            "tax_paise": claim["tax_paise"],
            "discount_paise": claim["discount_paise"],
            "printed_total_paise": claim["printed_total_paise"],
            "recommendation": _recommendation(claim),
            "refusal_reasons": claim["refusal_reasons"],
            "claude_costs": await store.claude_costs(claim_id),
            "decision": claim["decision"]
            and {
                "value": claim["decision"],
                "decided_by": claim["decided_by"],
                "reason": claim["decision_reason"],
                "decided_at": claim["decided_at"],
            },
        }

    @app.get("/photos/{photo_id}")
    async def get_photo(photo_id: UUID) -> FileResponse:
        photo = await store.photo(photo_id)
        if photo is None:
            raise HTTPException(404, "No photo has this ID.")
        return FileResponse(photo.path, media_type=photo.content_type)

    @app.post("/claims/{claim_id}/retry", status_code=202)
    async def retry_claim(claim_id: UUID) -> dict[str, Any]:
        async with claim_span("retry claim", claim_id), store.retrying(claim_id):
            # The run that failed the claim may not have closed yet, so it is ended first.
            await _start_assessment(
                claim_id,
                WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                "The retry could not be confirmed. If the claim is still failed, retry it again.",
                WorkflowIDConflictPolicy.TERMINATE_EXISTING,
            )
        return await get_claim(claim_id)

    @app.get("/review-queue")
    async def review_queue() -> list[dict[str, Any]]:
        return [
            {
                "id": claim["id"],
                "submitted_at": claim["submitted_at"],
                "recommendation": _recommendation(claim),
            }
            for claim in await store.claims_in_review()
        ]

    @app.put("/claims/{claim_id}/findings/{line_no}/correction")
    async def correct_finding(
        claim_id: UUID, line_no: int, correction: CorrectionRequest
    ) -> dict[str, Any]:
        claim = await get_claim(claim_id)
        # Checked first because a claim still being assessed has no lines yet.
        if claim["state"] != "in_review":
            raise WrongStateError(claim["state"], "in_review")
        current = {
            line["line_no"]: (line["correction"] or line)["finding"] for line in claim["findings"]
        }
        if line_no not in current:
            raise HTTPException(404, f"The bill has no line {line_no}.")
        if correction.finding == "linked":
            linked = correction.linked_line_no
            if linked is None or linked == line_no or current.get(linked) != "supported":
                raise HTTPException(422, "A linked finding must name another, supported line.")
        elif correction.linked_line_no is not None:
            raise HTTPException(422, "Only a linked finding can name another line.")
        async with claim_span("correct finding", claim_id):
            await store.correct_finding(
                claim_id, line_no, correction.finding, correction.linked_line_no
            )
        return await get_claim(claim_id)

    @app.post("/claims/{claim_id}/decision")
    async def decide_claim(claim_id: UUID, decision: DecisionRequest) -> dict[str, Any]:
        async with claim_span("decide claim", claim_id) as trace_parent:
            began, ended = await store.decide(claim_id, decision.value, decision.reason)
        if began is not None:
            record_reviewer_wait(trace_parent, claim_id, began, ended)
        return await get_claim(claim_id)

    # Last, so that the routes above come first. Without a build there is just the API.
    if web_dir is not None and web_dir.is_dir():
        app.mount("/", StaticFiles(directory=web_dir, html=True))

    return app


async def main() -> None:
    settings = Settings.from_env()
    setup_tracing("api")
    temporal = await connect_temporal(settings)
    async with open_store(settings.database_url, settings.upload_dir) as store:
        await store.create_schema()
        # Built by `npm run build` in web/, and by the Dockerfile.
        app = create_app(store, temporal, web_dir=Path("web/dist"))
        await uvicorn.Server(uvicorn.Config(app, host=settings.api_host, port=8000)).serve()


if __name__ == "__main__":
    asyncio.run(main())
