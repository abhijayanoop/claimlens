"""The business record: claims in PostgreSQL, uploaded files on disk."""

import asyncio
import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from claimlens.approval import APPROVAL_REASON
from claimlens.damage import PartStatus
from claimlens.models import (
    Bill,
    DecisionValue,
    Detections,
    Finding,
    FindingValue,
    Recommendation,
    ReusedPhoto,
    Upload,
)

UploadKind = Literal["photo", "bill"]

# The photos a claim's own are compared with: those of every other claim that was not refused.
_OTHERS_PHOTOS = (
    "SELECT u.id, u.content_type FROM uploads u JOIN claims c ON c.id = u.claim_id"
    " WHERE u.kind = 'photo' AND u.claim_id <> %(claim)s AND c.state <> 'refused'"
)


@dataclass(frozen=True)
class NewUpload:
    kind: UploadKind
    content_type: str
    data: bytes


class WrongStateError(Exception):
    """An action that needs one claim state was tried on a claim that is not in it."""

    def __init__(self, state: str | None, needed: str) -> None:
        super().__init__(state, needed)
        self.state = state  # None if the claim does not exist
        self.needed = needed


class Store:
    def __init__(
        self, pool: AsyncConnectionPool[AsyncConnection[DictRow]], upload_dir: Path
    ) -> None:
        self.pool = pool
        self.upload_dir = upload_dir

    async def create_schema(self) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(files("claimlens").joinpath("schema.sql").read_bytes())

    async def save_claim(
        self, idempotency_key: str, uploads: list[NewUpload], trace_parent: str | None
    ) -> tuple[UUID, str, str | None]:
        """Save a new claim, or find the one already saved under this key."""
        saved = [(uuid4(), upload) for upload in uploads]
        # Files go first, so a saved claim always has its files. If saving then fails they are left
        # behind, because a lost connection can hide a commit that succeeded.
        for upload_id, upload in saved:
            await asyncio.to_thread(self._path(upload_id).write_bytes, upload.data)
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "INSERT INTO claims (id, idempotency_key, trace_parent) VALUES (%s, %s, %s)"
                " ON CONFLICT (idempotency_key) DO NOTHING RETURNING id, state, trace_parent",
                (uuid4(), idempotency_key, trace_parent),
            )
            claim = await result.fetchone()
            if claim is not None:
                async with conn.cursor() as cursor:
                    await cursor.executemany(
                        "INSERT INTO uploads (id, claim_id, kind, position, content_type, sha256)"
                        " VALUES (%s, %s, %s, %s, %s, %s)",
                        [
                            (
                                upload_id,
                                claim["id"],
                                upload.kind,
                                position,
                                upload.content_type,
                                hashlib.sha256(upload.data).hexdigest(),
                            )
                            for position, (upload_id, upload) in enumerate(saved)
                        ],
                    )
                return claim["id"], claim["state"], claim["trace_parent"]
            result = await conn.execute(
                "SELECT id, state, trace_parent FROM claims WHERE idempotency_key = %s",
                (idempotency_key,),
            )
            claim = await result.fetchone()
            assert claim is not None
        for upload_id, _ in saved:
            self._path(upload_id).unlink()
        return claim["id"], claim["state"], claim["trace_parent"]

    async def trace_parent_of_key(self, idempotency_key: str) -> str | None:
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT trace_parent FROM claims WHERE idempotency_key = %s", (idempotency_key,)
            )
            row = await result.fetchone()
            return row["trace_parent"] if row else None

    async def trace_parent(self, claim_id: UUID) -> str | None:
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT trace_parent FROM claims WHERE id = %s", (claim_id,)
            )
            row = await result.fetchone()
            return row["trace_parent"] if row else None

    async def uploads(self, claim_id: UUID, kind: UploadKind) -> list[Upload]:
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT id, content_type FROM uploads WHERE claim_id = %s AND kind = %s"
                " ORDER BY position",
                (claim_id, kind),
            )
            return [self._upload(row) for row in await result.fetchall()]

    async def photo(self, photo_id: UUID) -> Upload | None:
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT id, content_type FROM uploads WHERE id = %s AND kind = 'photo'",
                (photo_id,),
            )
            row = await result.fetchone()
            return self._upload(row) if row else None

    async def save_embeddings(self, embeddings: list[tuple[UUID, list[float] | None]]) -> None:
        async with self.pool.connection() as conn, conn.cursor() as cursor:
            await cursor.executemany(
                "UPDATE uploads SET embedding = %s::vector WHERE id = %s",
                [(vector and str(vector), upload_id) for upload_id, vector in embeddings],
            )

    async def unembedded_photos(self, claim_id: UUID) -> list[Upload]:
        """Photos to compare with that have not been embedded, as their claim was never checked."""
        async with self.pool.connection() as conn:
            result = await conn.execute(
                _OTHERS_PHOTOS + " AND u.embedding IS NULL", {"claim": claim_id}
            )
            return [self._upload(row) for row in await result.fetchall()]

    async def photo_with_hash(self, claim_id: UUID, sha256: str) -> Upload | None:
        """The earliest photo of this very file to compare with."""
        async with self.pool.connection() as conn:
            result = await conn.execute(
                _OTHERS_PHOTOS + " AND u.sha256 = %(sha256)s"
                " ORDER BY c.submitted_at, u.position LIMIT 1",
                {"claim": claim_id, "sha256": sha256},
            )
            row = await result.fetchone()
            return self._upload(row) if row else None

    async def similar_photos(
        self, claim_id: UUID, embedding: list[float], at_least: float
    ) -> list[Upload]:
        """The photos to compare with that look most alike, closest first."""
        # shortcut: a heavily cropped original can be outranked by 20 other cars; raise the limit
        # if the evaluation or a large claim history shows misses.
        async with self.pool.connection() as conn:
            result = await conn.execute(
                _OTHERS_PHOTOS + " AND 1 - (u.embedding <=> %(like)s::vector) >= %(least)s"
                " ORDER BY u.embedding <=> %(like)s::vector, c.submitted_at LIMIT 20",
                {"claim": claim_id, "like": str(embedding), "least": at_least},
            )
            return [self._upload(row) for row in await result.fetchall()]

    async def save_reused_photos(self, claim_id: UUID, reused: list[ReusedPhoto]) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE claims SET reused_photos = %s WHERE id = %s AND state = 'assessing'",
                (Jsonb([photo.model_dump(mode="json") for photo in reused]), claim_id),
            )

    def _upload(self, row: DictRow) -> Upload:
        return Upload(row["id"], self._path(row["id"]), row["content_type"])

    # shortcut: the step writes do not check which workflow run sent them, so one that lands after
    # its run failed the claim can undo a retry, or leave it assessing with nothing running.
    # Store the run ID on the claim if that is ever seen.
    async def start_assessing(self, claim_id: UUID) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE claims SET state = 'assessing'"
                " WHERE id = %s AND state IN ('submitted', 'failed')",
                (claim_id,),
            )

    async def save_detections(
        self, claim_id: UUID, found: Detections, statuses: dict[str, PartStatus]
    ) -> None:
        document = found.model_dump(mode="json") | {"part_statuses": statuses}
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE claims SET detections = %s WHERE id = %s AND state = 'assessing'",
                (Jsonb(document), claim_id),
            )

    async def finish_assessment(
        self,
        claim_id: UUID,
        bill: Bill,
        findings: list[Finding],
        recommendation: Recommendation | None,
    ) -> None:
        """Save the evidence, and move the claim to review or approve it if nothing needs review.

        Does nothing unless the claim is still being assessed, so it can safely run twice.
        """
        by_line = {finding.line_no: finding for finding in findings}
        approved = recommendation is None
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "UPDATE claims SET state = %(state)s, tax_paise = %(tax)s,"
                " discount_paise = %(discount)s, printed_total_paise = %(total)s,"
                " recommendation = %(recommendation)s, review_reasons = %(review_reasons)s,"
                " decision = %(decision)s, decided_by = %(decided_by)s,"
                " decision_reason = %(reason)s,"
                " decided_at = CASE WHEN %(state)s = 'decided' THEN now() END,"
                " in_review_at = CASE WHEN %(state)s = 'in_review' THEN now() END"
                " WHERE id = %(id)s AND state = 'assessing'",
                {
                    "id": claim_id,
                    "state": "decided" if approved else "in_review",
                    "tax": bill.tax_paise,
                    "discount": bill.discount_paise,
                    "total": bill.printed_total_paise,
                    "recommendation": recommendation and recommendation.value,
                    "review_reasons": recommendation and recommendation.reasons,
                    "decision": "approved" if approved else None,
                    "decided_by": "system" if approved else None,
                    "reason": APPROVAL_REASON if approved else None,
                },
            )
            if result.rowcount == 0:
                return
            async with conn.cursor() as cursor:
                await cursor.executemany(
                    "INSERT INTO bill_lines (claim_id, line_no, description, amount_paise,"
                    " finding, photo_area, linked_line_no, disputed, before_opus)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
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
                            by_line[line.line_no].disputed,
                            by_line[line.line_no].before_opus,
                        )
                        for line in bill.lines
                    ],
                )

    async def refuse(self, claim_id: UUID, reasons: list[str]) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE claims SET state = 'refused', refusal_reasons = %s"
                " WHERE id = %s AND state = 'assessing'",
                (reasons, claim_id),
            )

    async def mark_failed(self, claim_id: UUID) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE claims SET state = 'failed'"
                " WHERE id = %s AND state IN ('submitted', 'assessing')",
                (claim_id,),
            )

    async def reserve(
        self, claim_id: UUID, model: str, day: date, microusd: int, daily_budget_microusd: int
    ) -> UUID | None:
        """Set money aside for one call, or return None if the day's budget cannot take it."""
        async with self.pool.connection() as conn:
            # One reservation at a time, so two calls can't both take the last of the budget.
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('claude_calls'))")
            result = await conn.execute(
                "INSERT INTO claude_calls (id, claim_id, model, day, cost_microusd)"
                " SELECT %(id)s, %(claim)s, %(model)s, %(day)s, %(cost)s WHERE %(cost)s +"
                " (SELECT coalesce(sum(cost_microusd), 0) FROM claude_calls WHERE day = %(day)s)"
                " <= %(budget)s RETURNING id",
                {
                    "id": uuid4(),
                    "claim": claim_id,
                    "model": model,
                    "day": day,
                    "cost": microusd,
                    "budget": daily_budget_microusd,
                },
            )
            row = await result.fetchone()
            return row["id"] if row else None

    async def settle(self, call_id: UUID, costs: list[tuple[str, int]]) -> None:
        """Replace a reservation with what each model really cost."""
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM claude_calls WHERE id = %s RETURNING claim_id, day", (call_id,)
            )
            reservation = await result.fetchone()
            if reservation is None:  # the claim was deleted
                return
            async with conn.cursor() as cursor:
                await cursor.executemany(
                    "INSERT INTO claude_calls (id, claim_id, model, day, cost_microusd)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    [
                        (uuid4(), reservation["claim_id"], model, reservation["day"], cost)
                        for model, cost in costs
                    ],
                )

    async def claude_costs(self, claim_id: UUID) -> list[DictRow]:
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT model, sum(cost_microusd)::bigint AS cost_microusd FROM claude_calls"
                " WHERE claim_id = %s GROUP BY model HAVING sum(cost_microusd) > 0 ORDER BY model",
                (claim_id,),
            )
            return await result.fetchall()

    @asynccontextmanager
    async def retrying(self, claim_id: UUID) -> AsyncIterator[None]:
        """Move a failed claim back to assessing. It stays failed if the block raises."""
        async with self.pool.connection() as conn:
            await self._lock(conn, claim_id, "failed")
            await conn.execute("UPDATE claims SET state = 'assessing' WHERE id = %s", (claim_id,))
            yield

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

    async def claims_in_review(self) -> list[DictRow]:
        """Oldest first."""
        # shortcut: returns every claim in review; add paging when the queue outgrows one screen.
        async with self.pool.connection() as conn:
            result = await conn.execute(
                "SELECT id, submitted_at, recommendation, review_reasons FROM claims"
                " WHERE state = 'in_review' ORDER BY submitted_at"
            )
            return await result.fetchall()

    async def correct_finding(
        self, claim_id: UUID, line_no: int, finding: FindingValue, linked_line_no: int | None
    ) -> None:
        """Record the reviewer's correction beside the original, replacing any earlier one."""
        async with self.pool.connection() as conn:
            await self._lock(conn, claim_id, "in_review")
            await conn.execute(
                "UPDATE bill_lines SET corrected_finding = %s, corrected_linked_line_no = %s"
                " WHERE claim_id = %s AND line_no = %s",
                (finding, linked_line_no, claim_id, line_no),
            )

    async def decide(
        self, claim_id: UUID, decision: DecisionValue, reason: str
    ) -> tuple[datetime | None, datetime]:
        """Record the reviewer's decision, and return when the wait for it began and ended."""
        async with self.pool.connection() as conn:
            await self._lock(conn, claim_id, "in_review")
            result = await conn.execute(
                "UPDATE claims SET state = 'decided', decision = %s, decided_by = 'reviewer',"
                " decision_reason = %s, decided_at = now() WHERE id = %s"
                " RETURNING in_review_at, decided_at",
                (decision, reason, claim_id),
            )
            row = await result.fetchone()
            assert row is not None
            return row["in_review_at"], row["decided_at"]

    async def _lock(self, conn: AsyncConnection[DictRow], claim_id: UUID, needed: str) -> None:
        """Hold the claim until the transaction ends, so that people act on it one at a time."""
        result = await conn.execute(
            "SELECT state FROM claims WHERE id = %s FOR UPDATE", (claim_id,)
        )
        claim = await result.fetchone()
        if claim is None or claim["state"] != needed:
            raise WrongStateError(claim["state"] if claim else None, needed)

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
