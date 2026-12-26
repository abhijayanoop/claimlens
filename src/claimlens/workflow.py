"""The assessment of one claim. The claim ID is the workflow ID.

It ends when the claim is approved, in review, refused or failed. Nothing runs while a claim
waits for its reviewer, so no timeout can decide it.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, date, timedelta
from uuid import UUID

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from claimlens.approval import refusal_reasons, review_recommendation
    from claimlens.damage import Cutoffs, confident, part_statuses
    from claimlens.findings import judge, supporting
    from claimlens.models import (
        Bill,
        BudgetExhausted,
        ClaudeCannotAnswer,
        Detections,
        Finding,
        LineCheck,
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
            ClaudeCannotAnswer.__name__,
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
        self,
        store: Store,
        models: Models,
        approval_limit_paise: int,
        cutoffs: Cutoffs,
        opus_recheck: bool,
    ) -> None:
        self.store = store
        self.models = models
        self.approval_limit_paise = approval_limit_paise
        self.cutoffs = cutoffs
        self.opus_recheck = opus_recheck

    @activity.defn
    async def start_assessing(self, claim_id: UUID) -> None:
        await self.store.start_assessing(claim_id)

    def _today(self) -> date:
        # The server's clock, which is also the one a waiting claim sleeps on.
        return activity.info().started_time.astimezone(UTC).date()

    @activity.defn
    async def read_bill(self, claim_id: UUID) -> Bill:
        [bill] = await self.store.uploads(claim_id, "bill")
        return await self.models.bill_reader.read(claim_id, self._today(), bill)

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
    ) -> list[LineCheck]:
        photos = await self.store.uploads(claim_id, "photo")
        return await self.models.line_checker.check(
            claim_id, self._today(), bill, detections, photos
        )

    @activity.defn
    async def judge_lines(
        self,
        claim_id: UUID,
        bill: Bill,
        detections: Detections,
        reused: list[ReusedPhoto],
        checks: list[LineCheck],
    ) -> list[Finding]:
        """The findings, after Opus has looked at the disputed lines if that could matter."""
        statuses = part_statuses(detections, self.cutoffs.overlap)
        before = judge(bill, checks, statuses)
        disputed = {finding.line_no for finding in before if finding.disputed}
        if not (self.opus_recheck and disputed):
            return before
        # Opus is asked only if it could get the claim approved, by supporting every disputed line.
        best = judge(bill, checks, statuses, supporting(disputed))
        if review_recommendation(bill, best, reused, self.approval_limit_paise) is not None:
            return before
        rechecks = await self.models.line_rechecker.recheck(
            claim_id,
            self._today(),
            bill,
            # A disputed line has exactly one check.
            [check for check in checks if check.line_no in disputed],
            await self.store.uploads(claim_id, "photo"),
        )
        after = judge(bill, checks, statuses, rechecks)
        for old, new in zip(before, after, strict=True):
            if old.disputed or old != new:
                new.before_opus = old.finding
        return after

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
            _waiting_for_budget(
                lambda: workflow.execute_activity_method(Steps.read_bill, claim_id, **STEP)
            ),
            workflow.execute_activity_method(Steps.detect_damage, claim_id, **STEP),
            workflow.execute_activity_method(Steps.find_reused_photos, claim_id, **STEP),
        )
        if reasons := refusal_reasons(bill, detections):
            await workflow.execute_activity_method(Steps.refuse, args=[claim_id, reasons], **STEP)
            return
        checks = await _waiting_for_budget(
            lambda: workflow.execute_activity_method(
                Steps.check_lines, args=[claim_id, bill, detections], **STEP
            )
        )
        findings = await _waiting_for_budget(
            lambda: workflow.execute_activity_method(
                Steps.judge_lines, args=[claim_id, bill, detections, reused, checks], **STEP
            )
        )
        await workflow.execute_activity_method(
            Steps.finish_assessment,
            args=[claim_id, bill, findings, reused],
            **STEP,
        )


async def _waiting_for_budget[T](step: Callable[[], Awaitable[T]]) -> T:
    """Run a step that calls Claude, waiting in `assessing` while the budget does not allow it."""
    while True:
        try:
            return await step()
        except ActivityError as error:
            cause = error.cause
            if not (isinstance(cause, ApplicationError) and cause.type == BudgetExhausted.__name__):
                raise
        await workflow.sleep(BUDGET_WAIT)
