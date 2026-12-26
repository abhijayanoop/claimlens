"""Settings, read from the environment."""

import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from temporalio.client import Client
from temporalio.contrib.opentelemetry import TracingInterceptor
from temporalio.contrib.pydantic import pydantic_data_converter

from claimlens.approval import DEFAULT_APPROVAL_LIMIT_PAISE
from claimlens.damage import Cutoffs
from claimlens.photos import MatchCutoffs

TASK_QUEUE = "claims"


@dataclass(frozen=True)
class Settings:
    database_url: str
    temporal_address: str
    upload_dir: Path
    api_host: str
    approval_limit_paise: int
    daily_budget_microusd: int
    opus_recheck: bool
    detector_url: str
    cutoffs: Cutoffs
    match_cutoffs: MatchCutoffs

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ["DATABASE_URL"],
            temporal_address=os.environ["TEMPORAL_ADDRESS"],
            upload_dir=Path(os.environ["UPLOAD_DIR"]),
            api_host=os.environ.get("API_HOST", "127.0.0.1"),
            approval_limit_paise=int(
                os.environ.get("APPROVAL_LIMIT_PAISE", DEFAULT_APPROVAL_LIMIT_PAISE)
            ),
            # Given in dollars, kept in millionths of one.
            daily_budget_microusd=int(
                Decimal(os.environ.get("CLAUDE_DAILY_BUDGET_USD") or "2") * 1_000_000
            ),
            opus_recheck=_env_switch("OPUS_RECHECK"),
            detector_url=os.environ.get("DETECTOR_URL", "http://127.0.0.1:8001"),
            cutoffs=Cutoffs(
                damage=float(os.environ.get("DAMAGE_CONFIDENCE") or Cutoffs.damage),
                part=float(os.environ.get("PART_CONFIDENCE") or Cutoffs.part),
                overlap=float(os.environ.get("PART_OVERLAP") or Cutoffs.overlap),
            ),
            match_cutoffs=MatchCutoffs(
                similarity=float(os.environ.get("PHOTO_SIMILARITY") or MatchCutoffs.similarity),
                keypoints=int(os.environ.get("PHOTO_KEYPOINTS") or MatchCutoffs.keypoints),
                share=float(os.environ.get("PHOTO_KEYPOINT_SHARE") or MatchCutoffs.share),
                keypoint_check=_env_switch("PHOTO_KEYPOINT_CHECK"),
            ),
        )


def _env_switch(name: str) -> bool:
    value = os.environ.get(name) or "on"
    # Anything else would quietly leave it on, and the evaluation would compare nothing.
    if value not in ("on", "off"):
        raise ValueError(f"{name} must be on or off.")
    return value == "on"


async def connect_temporal(settings: Settings) -> Client:
    return await Client.connect(
        settings.temporal_address,
        data_converter=pydantic_data_converter,
        interceptors=[TracingInterceptor()],  # the worker takes it from the client
    )
