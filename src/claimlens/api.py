"""The HTTP API."""

import asyncio
from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

import uvicorn
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

from claimlens.config import TASK_QUEUE, Settings, connect_temporal
from claimlens.store import NewUpload, Store, UploadKind, open_store
from claimlens.workflow import AssessClaim

MAX_PHOTOS = 10
MAX_UPLOAD_MB = 10
# Room for every allowed file plus 1 MB of form overhead. Stops a huge body filling the disk.
MAX_BODY_BYTES = ((MAX_PHOTOS + 1) * MAX_UPLOAD_MB + 1) * 1024 * 1024
PHOTO_SIGNATURES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}
BILL_SIGNATURES = {b"%PDF-": "application/pdf", **PHOTO_SIGNATURES}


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


def create_app(store: Store, temporal: Client, task_queue: str = TASK_QUEUE) -> FastAPI:
    app = FastAPI(title="ClaimLens")

    @app.post("/claims", status_code=202, max_body_size=MAX_BODY_BYTES)
    async def submit_claim(
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
        # Both are lists with defaults so that a wrong count gets our message.
        photos: Annotated[list[UploadFile], File()] = [],
        bill: Annotated[list[UploadFile], File()] = [],
    ) -> dict[str, Any]:
        if not 1 <= len(photos) <= MAX_PHOTOS:
            raise HTTPException(422, f"Send between 1 and {MAX_PHOTOS} photos.")
        if len(bill) != 1:
            raise HTTPException(422, "Send exactly one bill.")
        uploads = [
            await _read_upload(photo, "photo", f"Photo {n}", PHOTO_SIGNATURES, "JPEG or PNG")
            for n, photo in enumerate(photos, start=1)
        ]
        uploads.append(
            await _read_upload(bill[0], "bill", "The bill", BILL_SIGNATURES, "PDF, JPEG or PNG")
        )

        claim_id, state = await store.save_claim(idempotency_key, uploads)
        if state == "submitted":
            await _start_assessment(claim_id)
        return {"id": claim_id, "state": state}

    async def _start_assessment(claim_id: UUID) -> None:
        try:
            await temporal.start_workflow(
                AssessClaim.run,
                claim_id,
                id=str(claim_id),
                task_queue=task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                rpc_timeout=timedelta(seconds=10),
            )
        except WorkflowAlreadyStartedError:
            pass
        except RPCError as error:
            raise HTTPException(
                503,
                "The claim is saved but its assessment could not start."
                " Submit it again with the same Idempotency-Key.",
            ) from error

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
            "findings": [
                {
                    "line_no": line["line_no"],
                    "description": line["description"],
                    "amount_paise": line["amount_paise"],
                    "finding": line["finding"],
                    "evidence": {
                        "photo_area": line["photo_area"],
                        "linked_line_no": line["linked_line_no"],
                    },
                }
                for line in lines
            ],
            "tax_paise": claim["tax_paise"],
            "discount_paise": claim["discount_paise"],
            "printed_total_paise": claim["printed_total_paise"],
            "decision": claim["decision"]
            and {
                "value": claim["decision"],
                "decided_by": claim["decided_by"],
                "reason": claim["decision_reason"],
                "decided_at": claim["decided_at"],
            },
        }

    return app


async def main() -> None:
    settings = Settings.from_env()
    temporal = await connect_temporal(settings)
    async with open_store(settings.database_url, settings.upload_dir) as store:
        await store.create_schema()
        app = create_app(store, temporal)
        await uvicorn.Server(uvicorn.Config(app, host=settings.api_host, port=8000)).serve()


if __name__ == "__main__":
    asyncio.run(main())
