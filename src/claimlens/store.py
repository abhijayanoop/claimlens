"""The business record: claims in PostgreSQL, uploaded files on disk."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from claimlens.models import Bill, Finding, Upload

UploadKind = Literal["photo", "bill"]


@dataclass(frozen=True)
class NewUpload:
    kind: UploadKind
    content_type: str
    data: bytes


class Store:
    def __init__(
        self, pool: AsyncConnectionPool[AsyncConnection[DictRow]], upload_dir: Path
    ) -> None:
        self.pool = pool
        self.upload_dir = upload_dir

    async def create_schema(self) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(files("claimlens").joinpath("schema.sql").read_bytes())

    async def save_claim(self, idempotency_key: str, uploads: list[NewUpload]) -> tuple[UUID, str]:
        """Save a new claim, or find the one already saved under this key."""
        saved = [(uuid4(), upload) for upload in uploads]
        # Files go first, so a saved claim always has its files. If saving then fails they are left
        # behind, because a lost connection can hide a commit that succeeded.
        for upload_id, upload in saved:
            await asyncio.to_thread(self._path(upload_id).write_bytes, upload.data)
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "INSERT INTO claims (id, idempotency_key) VALUES (%s, %s)"
                " ON CONFLICT (idempotency_key) DO NOTHING RETURNING id, state",
                (uuid4(), idempotency_key),
            )
            claim = await result.fetchone()
            if claim is not None:
                async with conn.cursor() as cursor:
                    await cursor.executemany(
                        "INSERT INTO uploads (id, claim_id, kind, position, content_type)"
                        " VALUES (%s, %s, %s, %s, %s)",
                        [
                            (upload_id, claim["id"], upload.kind, position, upload.content_type)
                            for position, (upload_id, upload) in enumerate(saved)
                        ],
                    )
                return claim["id"], claim["state"]
            result = await conn.execute(
                "SELECT id, state FROM claims WHERE idempotency_key = %s", (idempotency_key,)
            )
            claim = await result.fetchone()
            assert claim is not None
        for upload_id, _ in saved:
            self._path(upload_id).unlink()
        return claim["id"], claim["state"]

    async def uploads(self, claim_id: UUID, kind: UploadKind) -> list[Upload]:
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT id, content_type FROM uploads WHERE claim_id = %s AND kind = %s"
                " ORDER BY position",
                (claim_id, kind),
            )
            return [
                Upload(row["id"], self._path(row["id"]), row["content_type"])
                for row in await result.fetchall()
            ]

    async def start_assessing(self, claim_id: UUID) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE claims SET state = 'assessing' WHERE id = %s AND state = 'submitted'",
                (claim_id,),
            )

    async def finish_assessment(
        self, claim_id: UUID, bill: Bill, findings: list[Finding], approval_reason: str | None
    ) -> None:
        """Save the evidence, and approve the claim or move it to review if no reason is given.

        Does nothing unless the claim is still being assessed, so it can safely run twice.
        """
        by_line = {finding.line_no: finding for finding in findings}
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "UPDATE claims SET state = %(state)s, tax_paise = %(tax)s,"
                " discount_paise = %(discount)s, printed_total_paise = %(total)s,"
                " decision = %(decision)s, decided_by = %(decided_by)s,"
                " decision_reason = %(reason)s,"
                " decided_at = CASE WHEN %(state)s = 'decided' THEN now() END"
                " WHERE id = %(id)s AND state = 'assessing'",
                {
                    "id": claim_id,
                    "state": "decided" if approval_reason else "in_review",
                    "tax": bill.tax_paise,
                    "discount": bill.discount_paise,
                    "total": bill.printed_total_paise,
                    "decision": "approved" if approval_reason else None,
                    "decided_by": "system" if approval_reason else None,
                    "reason": approval_reason,
                },
            )
            if result.rowcount == 0:
                return
            async with conn.cursor() as cursor:
                await cursor.executemany(
                    "INSERT INTO bill_lines (claim_id, line_no, description, amount_paise,"
                    " finding, photo_area, linked_line_no) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    [
                        (
                            claim_id,
                            line.line_no,
                            line.description,
                            line.amount_paise,
                            by_line[line.line_no].finding,
                            Jsonb(area.model_dump(mode="json"))
                            if (area := by_line[line.line_no].photo_area)
                            else None,
                            by_line[line.line_no].linked_line_no,
                        )
                        for line in bill.lines
                    ],
                )

    async def claim(self, claim_id: UUID) -> tuple[DictRow, list[dict[str, Any]]] | None:
        async with self.pool.connection() as conn:
            result = await conn.execute("SELECT * FROM claims WHERE id = %s", (claim_id,))
            claim = await result.fetchone()
            if claim is None:
                return None
            result = await conn.execute(
                "SELECT * FROM bill_lines WHERE claim_id = %s ORDER BY line_no", (claim_id,)
            )
            return claim, await result.fetchall()

    def _path(self, upload_id: UUID) -> Path:
        return self.upload_dir / str(upload_id)


@asynccontextmanager
async def open_store(database_url: str, upload_dir: Path) -> AsyncIterator[Store]:
    upload_dir.mkdir(parents=True, exist_ok=True)
    pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
        database_url,
        connection_class=AsyncConnection[DictRow],
        kwargs={"row_factory": dict_row},
        open=False,
    )
    async with pool:
        yield Store(pool, upload_dir)
