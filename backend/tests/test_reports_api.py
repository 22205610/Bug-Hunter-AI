"""GET /api/runs/{id}/report (FR-31): a self-contained HTML file and a PDF, both safe with
hostile content from the tested site."""

import base64
import re
import socketserver
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.config import Settings
from bughunter_api.reports import CSP, describe, duration, render_pdf
from bughunter_db import Bug, TestRun
from bughunter_db.enums import BugCategory, RunStatus, Severity, TriageStatus
from tests.seed import JPEG, SeededRun, seed_run
from tests.test_auth_api import assert_problem, register
from tests.test_projects_api import create

HOSTILE_NAME = "<img src=x onerror=alert(1)>Shop"


@pytest.fixture
async def dana(client: AsyncClient) -> AsyncClient:
    await register(client)
    return client


@pytest.fixture
async def run(dana: AsyncClient, db: AsyncSession, settings: Settings) -> SeededRun:
    project = (await create(dana, name=HOSTILE_NAME))["id"]
    seeded = await seed_run(
        db,
        project,
        settings.screenshot_dir,
        bugs=[
            ("low", Severity.LOW, BugCategory.VISUAL),
            ("crit", Severity.CRITICAL, BugCategory.CONSOLE),
        ],
    )
    await db.execute(
        update(TestRun)
        .where(TestRun.id == seeded.id)
        .values(config=TestRun.config.op("||")({"focus": "the <form>"}))
    )
    await db.execute(
        update(Bug).where(Bug.id == seeded.bugs["low"].id).values(triage=TriageStatus.CONFIRMED)
    )
    await db.commit()
    return seeded


async def report(
    client: AsyncClient, run_id: uuid.UUID, fmt: str = "html"
) -> tuple[int, dict[str, str], bytes]:
    response = await client.get(f"/api/runs/{run_id}/report", params={"format": fmt})
    return response.status_code, dict(response.headers), response.content


class TestHtml:
    async def test_a_self_contained_download(self, dana: AsyncClient, run: SeededRun) -> None:
        status, headers, body = await report(dana, run.id)

        assert status == 200
        assert headers["content-type"] == "text/html; charset=utf-8"
        assert headers["content-disposition"] == (
            f'attachment; filename="bughunter-report-{run.id}.html"'
        )
        assert headers["content-security-policy"] == CSP
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["cache-control"] == "private, no-store"
        page = body.decode()
        assert f'<meta http-equiv="Content-Security-Policy" content="{CSP}">' in page
        # Nothing is loaded from anywhere: every src is an embedded image.
        sources = re.findall(r'src="([^"]*)"', page)
        assert sources
        assert all(s.startswith("data:image/jpeg;base64,") for s in sources)
        assert base64.b64encode(JPEG).decode() in page

    async def test_the_content(self, dana: AsyncClient, run: SeededRun) -> None:
        page = (await report(dana, run.id))[2].decode()

        assert page.index("BUG-01: Bug crit") < page.index("BUG-02: Bug low")  # most severe first
        assert "1 critical, 0 high, 0 medium, 1 low" in page
        assert "triage: confirmed" in page
        assert "<li>Click &lt;Checkout&gt;</li>" in page
        assert page.count("<tr><td>") == 3  # one row per step
        assert "go to http://shop.test/" in page
        assert "Focus</th><td>the &lt;form&gt;" in page

    async def test_hostile_values_are_escaped(self, dana: AsyncClient, run: SeededRun) -> None:
        page = (await report(dana, run.id))[2].decode()

        assert "<script" not in page.lower()
        assert "onerror=alert(1)>" not in page
        assert "&lt;img src=x onerror=alert(1)&gt;Shop" in page
        assert "&lt;script&gt;alert(&#x27;crit&#x27;)&lt;/script&gt;" in page
        assert "About crit &lt;b&gt;bold&lt;/b&gt;" in page

    async def test_a_run_without_findings(
        self, dana: AsyncClient, db: AsyncSession, settings: Settings
    ) -> None:
        empty = await seed_run(
            db,
            (await create(dana))["id"],
            settings.screenshot_dir,
            steps=0,
            status=RunStatus.FAILED,
        )
        await db.execute(update(TestRun).where(TestRun.id == empty.id).values(error="no LLM"))
        await db.commit()

        page = (await report(dana, empty.id))[2].decode()

        assert "No bugs were found." in page
        assert "No steps were recorded." in page
        assert "failed (no LLM)" in page

    async def test_a_deleted_screenshot_is_left_out(
        self, dana: AsyncClient, run: SeededRun, settings: Settings
    ) -> None:
        (settings.screenshot_dir / run.screenshots[0].path).unlink()

        status, _, body = await report(dana, run.id)

        assert status == 200
        assert b"<img" not in body


class TestPdf:
    async def test_the_same_report_as_pdf(self, dana: AsyncClient, run: SeededRun) -> None:
        status, headers, body = await report(dana, run.id, "pdf")

        assert status == 200
        assert headers["content-type"] == "application/pdf"
        assert headers["content-disposition"].endswith(f'bughunter-report-{run.id}.pdf"')
        assert body.startswith(b"%PDF-")
        assert len(body) > 2000


class QuietServer(HTTPServer):
    def server_bind(self) -> None:
        """Without HTTPServer's reverse DNS lookup of the host, which can take half a minute."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class Listener:
    """An HTTP server that counts requests: the PDF renderer must make none."""

    def __init__(self) -> None:
        hits: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args: object) -> None:
                pass

        self.hits = hits
        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)


@pytest.fixture
def listener() -> Iterator[Listener]:
    server = Listener()
    server.thread.start()
    yield server
    server.server.shutdown()
    server.server.server_close()


def hostile_document(url: str) -> str:
    return f"""<html><head><link rel="stylesheet" href="{url}/style.css">
    <style>@import url("{url}/import.css"); body {{ background: url("{url}/bg.png"); }}</style>
    </head><body><img src="{url}/img.png"><img src="file:///etc/hosts"><p>text</p></body></html>"""


def test_the_pdf_renderer_fetches_nothing(listener: Listener) -> None:
    """Defence in depth behind escaping: even injected markup cannot make it call out."""
    pdf = render_pdf(hostile_document(listener.url))

    assert pdf.startswith(b"%PDF-")
    assert listener.hits == []


def test_without_the_restriction_it_would_fetch(listener: Listener) -> None:
    """Positive control: the listener does see WeasyPrint's default fetcher."""
    from weasyprint import HTML

    HTML(string=hostile_document(listener.url)).write_pdf()

    assert "/img.png" in listener.hits


class TestRules:
    async def test_not_before_the_run_has_finished(
        self, dana: AsyncClient, run: SeededRun, db: AsyncSession
    ) -> None:
        await db.execute(
            update(TestRun).where(TestRun.id == run.id).values(status=RunStatus.RUNNING)
        )
        await db.commit()

        response = await dana.get(f"/api/runs/{run.id}/report")

        assert_problem(response, 409)

    async def test_someone_elses_report_is_not_found(self, run: SeededRun, app: FastAPI) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as eve:
            await register(eve, "eve@example.com")

            assert_problem(await eve.get(f"/api/runs/{run.id}/report"), 404)

    async def test_an_unknown_format_is_rejected(self, dana: AsyncClient, run: SeededRun) -> None:
        assert_problem(await dana.get(f"/api/runs/{run.id}/report?format=docx"), 422)


@pytest.mark.parametrize(
    ("action", "text"),
    [
        ({"type": "navigate", "url": "http://a.test/"}, "go to http://a.test/"),
        ({"type": "click", "element_id": "e-1a2b3c"}, "click e-1a2b3c"),
        ({"type": "type", "element_id": "e-1", "text": 'a"b'}, 'type "a\\"b" into e-1'),
        ({"type": "select", "element_id": "e-2", "option": "XL"}, 'select "XL" in e-2'),
        (
            {
                "type": "fill",
                "fields": [
                    {"element_id": "e-1", "value": "Ada"},
                    {"element_id": "e-2", "value": "x" * 99},
                ],
            },
            f'fill e-1="Ada", e-2="{"x" * 60}" and submit',
        ),
        (
            {"type": "fill", "fields": [{"element_id": "e-1", "value": ""}], "submit": False},
            'fill e-1=""',
        ),
        ({"type": "scroll", "direction": "down"}, "scroll down"),
        ({"type": "back"}, "go back"),
        ({"type": "wait"}, "wait"),
        ({}, "none"),
    ],
)
def test_actions_are_described(action: dict[str, object], text: str) -> None:
    assert describe(action) == text


def test_duration_needs_both_times() -> None:
    start = datetime(2026, 12, 6, 12, tzinfo=UTC)
    run = TestRun(started_at=start, finished_at=start + timedelta(seconds=125))

    assert duration(run) == "2 min 5 s"
    assert duration(TestRun(started_at=start)) == "-"
