"""The assessment of one claim. The claim ID is the workflow ID."""

import asyncio
from datetime import timedelta
from uuid import UUID

from temporalio import activity, workflow

with workflow.unsafe.imports_passed_through():
    from claimlens.approval import can_approve
    from claimlens.models import Bill, Detection, Finding, Models, ReusedPhoto
    from claimlens.store import Store

STEP_TIMEOUT = timedelta(minutes=2)


class Steps:
    """The steps of an assessment. Each can safely run twice."""

    def __init__(self, store: Store, models: Models, approval_limit_paise: int) -> None:
        self.store = store
        self.models = models
        self.approval_limit_paise = approval_limit_paise

    @activity.defn
    async def start_assessing(self, claim_id: UUID) -> None:
        await self.store.start_assessing(claim_id)

    @activity.defn
    async def read_bill(self, claim_id: UUID) -> Bill:
        [bill] = await self.store.uploads(claim_id, "bill")
        return await self.models.bill_reader.read(bill)

    @activity.defn
    async def detect_damage(self, claim_id: UUID) -> list[Detection]:
        return await self.models.detector.detect(await self.store.uploads(claim_id, "photo"))

    @activity.defn
    async def find_reused_photos(self, claim_id: UUID) -> list[ReusedPhoto]:
        photos = await self.store.uploads(claim_id, "photo")
        return await self.models.photo_checker.find_reused(claim_id, photos)

    @activity.defn
    async def check_lines(
        self, claim_id: UUID, bill: Bill, detections: list[Detection]
    ) -> list[Finding]:
        photos = await self.store.uploads(claim_id, "photo")
        return await self.models.line_checker.check(bill, detections, photos)

    @activity.defn
    async def finish_assessment(
        self, claim_id: UUID, bill: Bill, findings: list[Finding], reused: list[ReusedPhoto]
    ) -> None:
        approved = can_approve(bill, findings, reused, self.approval_limit_paise)
        reason = (
            "Every bill line is supported or linked, no photo is reused, the bill adds up"
            " and the total is within the automatic approval limit."
        )
        await self.store.finish_assessment(claim_id, bill, findings, reason if approved else None)


@workflow.defn
class AssessClaim:
    @workflow.run
    async def run(self, claim_id: UUID) -> None:
        await workflow.execute_activity_method(
            Steps.start_assessing, claim_id, start_to_close_timeout=STEP_TIMEOUT
        )
        bill, detections, reused = await asyncio.gather(
            workflow.execute_activity_method(
                Steps.read_bill, claim_id, start_to_close_timeout=STEP_TIMEOUT
            ),
            workflow.execute_activity_method(
                Steps.detect_damage, claim_id, start_to_close_timeout=STEP_TIMEOUT
            ),
            workflow.execute_activity_method(
                Steps.find_reused_photos, claim_id, start_to_close_timeout=STEP_TIMEOUT
            ),
        )
        findings = await workflow.execute_activity_method(
            Steps.check_lines,
            args=[claim_id, bill, detections],
            start_to_close_timeout=STEP_TIMEOUT,
        )
        await workflow.execute_activity_method(
            Steps.finish_assessment,
            args=[claim_id, bill, findings, reused],
            start_to_close_timeout=STEP_TIMEOUT,
        )
