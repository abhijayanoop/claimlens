"""The assessment of one claim. The claim ID is the workflow ID.

It ends when the claim is approved, in review, refused or failed. Nothing runs while a claim
waits for its reviewer, so no timeout can decide it.
"""

import asyncio
from datetime import UTC, timedelta
from uuid import UUID

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from claimlens.approval import refusal_reasons, review_recommendation
    from claimlens.damage import Cutoffs, confident, part_statuses
    from claimlens.models import (
        Bill,
        BillNotRead,
        BudgetExhausted,
        Detections,
        Finding,
        Models,
        ReusedPhoto,
    )
    from claimlens.store import Store

STEP_TIMEOUT = timedelta(minutes=2)
# How each step of the assessment is retried. The hour includes time spent waiting for a worker.
STEP = workflow.ActivityConfig(
    start_to_close_timeout=STEP_TIMEOUT,
    schedule_to_close_timeout=timedelta(hours=1),
    retry_policy=RetryPolicy(
        maximum_interval=timedelta(minutes=5),
        # By class name. The last two are Anthropic refusing a request that will never be valid.
        non_retryable_error_types=[
            BudgetExhausted.__name__,
            BillNotRead.__name__,
            "BadRequestError",
            "RequestTooLargeError",
        ],
    ),
)
# How often a claim waiting for Claude budget looks again. The budget resets at midnight UTC.
BUDGET_WAIT = timedelta(minutes=10)


class Steps:
    """The steps of an assessment. Each can safely run twice."""

    def __init__(
        self, store: Store, models: Models, approval_limit_paise: int, cutoffs: Cutoffs
    ) -> None:
        self.store = store
        self.models = models
        self.approval_limit_paise = approval_limit_paise
        self.cutoffs = cutoffs

    @activity.defn
    async def start_assessing(self, claim_id: UUID) -> None:
        await self.store.start_assessing(claim_id)

    @activity.defn
    async def read_bill(self, claim_id: UUID) -> Bill:
        [bill] = await self.store.uploads(claim_id, "bill")
        # The server's clock, which is also the one a waiting claim sleeps on.
        today = activity.info().started_time.astimezone(UTC).date()
        return await self.models.bill_reader.read(claim_id, today, bill)

    @activity.defn
    async def detect_damage(self, claim_id: UUID) -> Detections:
        photos = await self.store.uploads(claim_id, "photo")
        found = confident(await self.models.detector.detect(photos), self.cutoffs)
        statuses = part_statuses(found, self.cutoffs.overlap)
        await self.store.save_detections(claim_id, found, statuses)
        return found

    @activity.defn
    async def find_reused_photos(self, claim_id: UUID) -> list[ReusedPhoto]:
        photos = await self.store.uploads(claim_id, "photo")
        return await self.models.photo_checker.find_reused(claim_id, photos)

    @activity.defn
    async def refuse(self, claim_id: UUID, reasons: list[str]) -> None:
        await self.store.refuse(claim_id, reasons)

    @activity.defn
    async def mark_failed(self, claim_id: UUID) -> None:
        await self.store.mark_failed(claim_id)

    @activity.defn
    async def check_lines(
        self, claim_id: UUID, bill: Bill, detections: Detections
    ) -> list[Finding]:
        photos = await self.store.uploads(claim_id, "photo")
        return await self.models.line_checker.check(bill, detections, photos)

    @activity.defn
    async def finish_assessment(
        self, claim_id: UUID, bill: Bill, findings: list[Finding], reused: list[ReusedPhoto]
    ) -> None:
        recommendation = review_recommendation(bill, findings, reused, self.approval_limit_paise)
        await self.store.finish_assessment(claim_id, bill, findings, recommendation)


@workflow.defn
class AssessClaim:
    @workflow.run
    async def run(self, claim_id: UUID) -> None:
        try:
            await self._assess(claim_id)
        except ActivityError:
            # No time limit here: the outage that failed the step may still be going on.
            await workflow.execute_activity_method(
                Steps.mark_failed, claim_id, start_to_close_timeout=STEP_TIMEOUT
            )
            raise

    async def _assess(self, claim_id: UUID) -> None:
        await workflow.execute_activity_method(Steps.start_assessing, claim_id, **STEP)
        bill, detections, reused = await asyncio.gather(
            self._read_bill(claim_id),
            workflow.execute_activity_method(Steps.detect_damage, claim_id, **STEP),
            workflow.execute_activity_method(Steps.find_reused_photos, claim_id, **STEP),
        )
        if reasons := refusal_reasons(bill, detections):
            await workflow.execute_activity_method(Steps.refuse, args=[claim_id, reasons], **STEP)
            return
        findings = await workflow.execute_activity_method(
            Steps.check_lines,
            args=[claim_id, bill, detections],
            **STEP,
        )
        await workflow.execute_activity_method(
            Steps.finish_assessment,
            args=[claim_id, bill, findings, reused],
            **STEP,
        )

    async def _read_bill(self, claim_id: UUID) -> Bill:
        """Read the bill, waiting in `assessing` for as long as the budget does not allow it."""
        while True:
            try:
                return await workflow.execute_activity_method(Steps.read_bill, claim_id, **STEP)
            except ActivityError as error:
                cause = error.cause
                if not (
                    isinstance(cause, ApplicationError) and cause.type == BudgetExhausted.__name__
                ):
                    raise
            await workflow.sleep(BUDGET_WAIT)
