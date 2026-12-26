"""The real Sonnet line checker, with only Anthropic's HTTP API replaced."""

import base64
import io
import json
from datetime import timedelta
from typing import Any

import httpx2
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient
from PIL import Image

from claimlens.claude import SonnetLineChecker
from claimlens.fakes import fake_models
from claimlens.models import Models

from .conftest import System
from .test_read_bill import BUDGET, CALL_COST, FakeAnthropic

# The fake detector finds a damaged front bumper, and the fake bill charges to replace and paint it.
BUMPER = {
    "line_no": 1,
    "part": "Front-bumper",
    "work": "part",
    "verdict": "supported",
    "area": {"photo": 1, "left": 156.8, "top": 392, "right": 784, "bottom": 2000},
}
PAINT = BUMPER | {"line_no": 2, "work": "paint", "verdict": "unclear", "area": None}


def answering(*lines: dict[str, Any]) -> FakeAnthropic:
    return FakeAnthropic({"lines": list(lines)})


def real_checker(system: System, api: FakeAnthropic, budget: int = BUDGET) -> Models:
    client = AsyncAnthropic(
        api_key="test",
        max_retries=0,
        http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(api.handle)),
    )
    return fake_models(line_checker=SonnetLineChecker(client, system.store, budget))


def photo_on_its_side() -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6  # stored lying on its side, as phones do
    data = io.BytesIO()
    Image.new("RGB", (4000, 2000)).save(data, "JPEG", exif=exif)
    return data.getvalue()


async def submit(system: System) -> str:
    claim_id: str = (await system.submit(photos=[photo_on_its_side()])).json()["id"]
    return claim_id


async def assess(system: System, api: FakeAnthropic, state: str) -> Any:
    claim_id = await submit(system)
    async with system.worker(real_checker(system, api)):
        return await system.wait_for(claim_id, state)


async def test_sonnet_checks_the_lines_against_the_upright_photos(system: System) -> None:
    api = answering(BUMPER, PAINT)

    claim = await assess(system, api, "decided")

    [request] = api.requests
    assert request["model"] == "claude-sonnet-5-6"
    label, image, lines = request["messages"][0]["content"]
    assert label["text"] == "Photo 1, 784 x 1568 pixels:"
    with Image.open(io.BytesIO(base64.b64decode(image["source"]["data"]))) as sent:
        assert sent.size == (784, 1568)
    assert json.loads(lines["text"].split("\n", 1)[1]) == [
        {"line_no": 1, "description": "Front bumper replacement"},
        {"line_no": 2, "description": "Front bumper painting"},
    ]
    first, second = claim["findings"]
    assert first["finding"] == "supported"
    # The box, as fractions of the photo and cut to what is inside it.
    assert first["evidence"]["photo_area"] == {
        "photo_id": claim["photos"][0]["id"],
        "x": 0.2,
        "y": 0.25,
        "width": 0.8,
        "height": 0.75,
    }
    assert second["finding"] == "linked"
    assert claim["claude_costs"] == [{"model": "claude-sonnet-5-6", "cost_microusd": CALL_COST}]


async def test_a_disputed_line_sends_the_claim_to_review(system: System) -> None:
    unclear = BUMPER | {"verdict": "unclear", "area": None}

    claim = await assess(system, answering(unclear, PAINT | {"work": "part"}), "in_review")

    assert [(f["finding"], f["disputed"]) for f in claim["findings"]] == [("unexplained", True)] * 2
    assert claim["recommendation"]["reasons"][0].startswith("Line 1 is disputed")


async def test_a_box_in_a_photo_that_was_not_sent_is_no_evidence(system: System) -> None:
    area = {"photo": 2, "left": 0, "top": 0, "right": 100, "bottom": 100}
    elsewhere = BUMPER | {"area": area}

    claim = await assess(system, answering(elsewhere, PAINT), "in_review")

    assert claim["findings"][0]["disputed"]
    assert claim["findings"][0]["evidence"]["photo_area"] is None


async def test_the_line_check_waits_for_budget_like_the_bill_reading(system: System) -> None:
    api = answering(BUMPER, PAINT)
    first = await submit(system)

    # Room for one call a day at its worst case.
    async with system.worker(real_checker(system, api, budget=180_000)):
        await system.wait_for(first, "decided")
        second = await submit(system)
        await system.wait_for(second, "assessing")
        await system.env.sleep(timedelta(days=1, minutes=15))
        await system.wait_for(second, "decided")

    assert len(api.requests) == 2
