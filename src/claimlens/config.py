"""Settings, read from the environment."""

import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter

from claimlens.approval import DEFAULT_APPROVAL_LIMIT_PAISE

TASK_QUEUE = "claims"


@dataclass(frozen=True)
class Settings:
    database_url: str
    temporal_address: str
    upload_dir: Path
    api_host: str
    approval_limit_paise: int
    daily_budget_microusd: int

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
        )


async def connect_temporal(settings: Settings) -> Client:
    return await Client.connect(settings.temporal_address, data_converter=pydantic_data_converter)
