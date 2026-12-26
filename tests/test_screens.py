from pathlib import Path

import httpx

from claimlens.api import create_app

from .conftest import System


async def test_the_api_serves_the_screens_beside_its_own_routes(
    system: System, tmp_path: Path
) -> None:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<title>ClaimLens</title>")
    app = create_app(system.store, system.temporal, system.task_queue, web)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as api:
        page = await api.get("/")
        assert page.status_code == 200
        assert page.text == "<title>ClaimLens</title>"
        assert (await api.get("/review-queue")).json() == []
