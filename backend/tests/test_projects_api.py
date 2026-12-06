"""/api/projects/*: US-3 (isolation), US-4 (manage), US-5 (credentials), US-6 (consent),
end to end against real PostgreSQL."""

import uuid
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.config import Settings
from bughunter_api.main import create_app
from bughunter_api.security import Passwords
from bughunter_db import Bug, Project, ProjectCredentials, RunEvent, Screenshot, Step, TestRun, User
from bughunter_db.enums import BugCategory, RunStatus, Severity, StepOutcome
from tests.conftest import CREDENTIALS_KEY, Clock, csrf
from tests.test_auth_api import assert_problem, register

SHOP = "https://shop.example.com"


async def create(client: AsyncClient, **body: Any) -> dict[str, Any]:
    response = await client.post(
        "/api/projects", json={"name": "Shop", "base_url": SHOP} | body, headers=csrf(client)
    )
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


async def patch(client: AsyncClient, project_id: str, **body: Any) -> Response:
    return await client.patch(f"/api/projects/{project_id}", json=body, headers=csrf(client))


async def put_credentials(
    client: AsyncClient, project_id: str, username: str = "qa-user", password: str = "pw-s3cret!"
) -> Response:
    return await client.put(
        f"/api/projects/{project_id}/credentials",
        json={"username": username, "password": password},
        headers=csrf(client),
    )


async def consent(client: AsyncClient, project_id: str) -> Response:
    return await client.post(
        f"/api/projects/{project_id}/consent", json={"confirmed": True}, headers=csrf(client)
    )


@pytest.fixture
async def dana(client: AsyncClient) -> AsyncClient:
    await register(client)
    return client


@pytest.fixture
async def eve(app: FastAPI) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as other:
        await register(other, "eve@example.com")
        yield other


class TestCreateAndList:
    async def test_a_new_project_appears_in_my_list(self, dana: AsyncClient) -> None:
        created = await create(dana, description="Main shop")
        assert created | {"id": None, "created_at": None, "updated_at": None} == {
            "id": None,
            "name": "Shop",
            "base_url": SHOP,
            "description": "Main shop",
            "has_consent": False,
            "consent_confirmed_at": None,
            "has_credentials": False,
            "credentials_username": None,
            "created_at": None,
            "updated_at": None,
        }
        page = (await dana.get("/api/projects")).json()
        assert page == {"total": 1, "limit": 20, "offset": 0, "items": [created]}

    @pytest.mark.parametrize(
        "url",
        [
            "ftp://x",
            "not a url",
            "shop.example.com",
            "https://",
            "https://user:pw@shop.example.com",
            "https://shop.example.com/a b",
            "https://shop.example.com:99999",
            "javascript:alert(1)",
            "https://" + "a" * 2050 + ".com",
        ],
    )
    async def test_only_http_urls_are_accepted(self, dana: AsyncClient, url: str) -> None:
        response = await dana.post(
            "/api/projects", json={"name": "x", "base_url": url}, headers=csrf(dana)
        )
        body = assert_problem(response, 422)
        assert [e["field"] for e in body["errors"]] == ["base_url"]
        assert (await dana.get("/api/projects")).json()["total"] == 0

    async def test_url_error_uses_the_story_wording(self, dana: AsyncClient) -> None:
        response = await dana.post(
            "/api/projects", json={"name": "x", "base_url": "ftp://x"}, headers=csrf(dana)
        )
        assert "enter an http(s) URL" in response.json()["errors"][0]["message"]

    @pytest.mark.parametrize(
        ("given", "stored"),
        [
            ("HTTPS://Shop.example.com/Path", "https://Shop.example.com/Path"),
            ("  http://localhost:8080  ", "http://localhost:8080"),
            ("http://127.0.0.1:8080/", "http://127.0.0.1:8080/"),
        ],
    )
    async def test_urls_are_tidied_not_rewritten(
        self, dana: AsyncClient, given: str, stored: str
    ) -> None:
        assert (await create(dana, base_url=given))["base_url"] == stored

    @pytest.mark.parametrize(
        ("body", "field"),
        [
            ({"name": "", "base_url": SHOP}, "name"),
            ({"name": "   ", "base_url": SHOP}, "name"),
            ({"name": "x" * 101, "base_url": SHOP}, "name"),
            ({"base_url": SHOP}, "name"),
            ({"name": "x"}, "base_url"),
            ({"name": "x", "base_url": SHOP, "description": "d" * 1001}, "description"),
            ({"name": "x", "base_url": SHOP, "owner_id": str(uuid.uuid4())}, "owner_id"),
        ],
    )
    async def test_invalid_fields(
        self, dana: AsyncClient, body: dict[str, Any], field: str
    ) -> None:
        response = await dana.post("/api/projects", json=body, headers=csrf(dana))
        assert field in {e["field"] for e in assert_problem(response, 422)["errors"]}

    async def test_empty_description_is_stored_as_none(self, dana: AsyncClient) -> None:
        assert (await create(dana, description=""))["description"] is None

    async def test_newest_first_with_pages(self, dana: AsyncClient) -> None:
        ids = [(await create(dana, name=f"P{i}"))["id"] for i in range(5)]
        page1 = (await dana.get("/api/projects", params={"limit": 2})).json()
        page3 = (await dana.get("/api/projects", params={"limit": 2, "offset": 4})).json()
        assert page1["total"] == 5
        assert [p["id"] for p in page1["items"]] == ids[::-1][:2]
        assert [p["id"] for p in page3["items"]] == ids[:1]

    @pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
    async def test_page_bounds(self, dana: AsyncClient, params: dict[str, int]) -> None:
        assert_problem(await dana.get("/api/projects", params=params), 422)


class TestIsolation:
    """US-3: another user's project does not exist for me."""

    async def test_my_list_contains_only_my_projects(
        self, dana: AsyncClient, eve: AsyncClient
    ) -> None:
        mine = await create(dana)
        await create(eve, name="Eve's")
        items = (await dana.get("/api/projects")).json()["items"]
        assert [p["id"] for p in items] == [mine["id"]]

    @pytest.mark.parametrize(
        ("method", "suffix", "body"),
        [
            ("GET", "", None),
            ("PATCH", "", {"name": "pwned"}),
            ("DELETE", "", None),
            ("POST", "/consent", {"confirmed": True}),
            ("PUT", "/credentials", {"username": "u", "password": "p"}),
            ("DELETE", "/credentials", None),
        ],
    )
    async def test_every_operation_on_someone_elses_project_is_404(
        self,
        dana: AsyncClient,
        eve: AsyncClient,
        db: AsyncSession,
        method: str,
        suffix: str,
        body: dict[str, Any] | None,
    ) -> None:
        theirs = await create(eve, name="Eve's")
        await put_credentials(eve, theirs["id"])
        response = await dana.request(
            method, f"/api/projects/{theirs['id']}{suffix}", json=body, headers=csrf(dana)
        )
        assert assert_problem(response, 404)["detail"] == "Project not found."
        # and nothing changed
        project = await db.get(Project, uuid.UUID(theirs["id"]))
        assert project is not None
        assert project.name == "Eve's"
        assert project.consent_confirmed_at is None
        assert await db.get(ProjectCredentials, project.id) is not None

    async def test_missing_and_foreign_projects_look_the_same(
        self, dana: AsyncClient, eve: AsyncClient
    ) -> None:
        theirs = await create(eve)
        foreign = await dana.get(f"/api/projects/{theirs['id']}")
        missing = await dana.get(f"/api/projects/{uuid.uuid4()}")
        assert foreign.json() == missing.json()

    async def test_a_malformed_id_is_a_validation_error(self, dana: AsyncClient) -> None:
        assert_problem(await dana.get("/api/projects/42"), 422)

    async def test_the_repository_refuses_a_foreign_project_object(
        self, dana: AsyncClient, eve: AsyncClient, db: AsyncSession
    ) -> None:
        from bughunter_api.repositories.projects import ProjectRepository

        theirs = await create(eve)
        project = await db.get(Project, uuid.UUID(theirs["id"]))
        dana_user = await db.scalar(select(User).where(User.email == "dana@example.com"))
        assert project is not None
        assert dana_user is not None
        repo = ProjectRepository(db, dana_user.id)
        with pytest.raises(PermissionError):
            await repo.delete_credentials(project)


class TestAuthRequired:
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/projects"),
            ("POST", "/api/projects"),
            ("GET", f"/api/projects/{uuid.uuid4()}"),
        ],
    )
    async def test_without_a_session(self, client: AsyncClient, method: str, path: str) -> None:
        client.cookies.set("csrf_token", "t" * 43, domain="test.local")
        response = await client.request(
            method, path, json={"name": "x", "base_url": SHOP}, headers={"X-CSRF-Token": "t" * 43}
        )
        assert_problem(response, 401)

    @pytest.mark.parametrize(
        ("method", "suffix"),
        [("PATCH", ""), ("DELETE", ""), ("POST", "/consent"), ("PUT", "/credentials")],
    )
    async def test_changes_need_the_csrf_header(
        self, dana: AsyncClient, method: str, suffix: str
    ) -> None:
        project = await create(dana)
        response = await dana.request(
            method, f"/api/projects/{project['id']}{suffix}", json={"name": "x"}
        )
        assert_problem(response, 403)


class TestUpdate:
    async def test_rename_and_describe(self, dana: AsyncClient, clock: Clock) -> None:
        project = await create(dana)
        response = await patch(dana, project["id"], name="Renamed", description="Notes")
        assert response.status_code == 200
        assert (response.json()["name"], response.json()["description"]) == ("Renamed", "Notes")
        assert response.json()["updated_at"] >= project["updated_at"]

    async def test_empty_description_clears_it(self, dana: AsyncClient) -> None:
        project = await create(dana, description="old")
        assert (await patch(dana, project["id"], description="")).json()["description"] is None

    async def test_untouched_fields_stay(self, dana: AsyncClient) -> None:
        project = await create(dana, description="keep")
        updated = (await patch(dana, project["id"], name="New")).json()
        assert (updated["base_url"], updated["description"]) == (SHOP, "keep")

    @pytest.mark.parametrize(
        "body",
        [{}, {"name": None}, {"base_url": None}, {"name": ""}, {"base_url": "ftp://x"}, {"x": 1}],
    )
    async def test_invalid_updates(self, dana: AsyncClient, body: dict[str, Any]) -> None:
        project = await create(dana)
        assert_problem(await patch(dana, project["id"], **body), 422)

    async def test_a_new_url_clears_consent(self, dana: AsyncClient) -> None:
        project = await create(dana)
        await consent(dana, project["id"])
        updated = (await patch(dana, project["id"], base_url=SHOP + "/v2")).json()
        assert updated["has_consent"] is False
        assert updated["consent_confirmed_at"] is None

    async def test_the_same_url_keeps_consent(self, dana: AsyncClient) -> None:
        project = await create(dana)
        await consent(dana, project["id"])
        assert (await patch(dana, project["id"], base_url=SHOP, name="x")).json()["has_consent"]

    async def test_a_new_site_deletes_the_stored_login(self, dana: AsyncClient) -> None:
        project = await create(dana)
        await put_credentials(dana, project["id"])
        updated = (await patch(dana, project["id"], base_url="https://other.example.com")).json()
        assert updated["has_credentials"] is False

    @pytest.mark.parametrize(
        "new_url", [SHOP + "/checkout", "https://SHOP.example.com", "https://shop.example.com:443/"]
    )
    async def test_the_same_site_keeps_the_stored_login(
        self, dana: AsyncClient, new_url: str
    ) -> None:
        project = await create(dana)
        await put_credentials(dana, project["id"])
        updated = (await patch(dana, project["id"], base_url=new_url)).json()
        assert updated["has_credentials"] is True
        assert updated["has_consent"] is False  # consent still follows the exact URL

    @pytest.mark.parametrize(
        "new_url",
        ["http://shop.example.com", "https://shop.example.com:8443", "https://a.shop.example.com"],
    )
    async def test_scheme_port_or_host_changes_are_another_site(
        self, dana: AsyncClient, new_url: str
    ) -> None:
        project = await create(dana)
        await put_credentials(dana, project["id"])
        assert (await patch(dana, project["id"], base_url=new_url)).json()[
            "has_credentials"
        ] is False


class TestDelete:
    async def test_removes_the_project_and_all_its_run_data(
        self, dana: AsyncClient, db: AsyncSession
    ) -> None:
        project = await create(dana)
        await put_credentials(dana, project["id"])
        run = TestRun(project_id=uuid.UUID(project["id"]), status=RunStatus.COMPLETED, config={})
        db.add(run)
        await db.flush()
        shot = Screenshot(
            run_id=run.id, path="x.png", width=1, height=1, size_bytes=1, sha256="0" * 64
        )
        db.add(shot)
        await db.flush()
        db.add_all(
            [
                Step(run_id=run.id, idx=0, action={}, outcome=StepOutcome.SUCCESS),
                Bug(
                    run_id=run.id,
                    fingerprint="f" * 40,
                    category=BugCategory.CONSOLE,
                    severity=Severity.LOW,
                    title="t",
                    url=SHOP,
                    detector="console",
                    evidence={},
                    repro_steps=[],
                ),
                RunEvent(run_id=run.id, seq=0, type="status", payload={}),
            ]
        )
        await db.commit()
        response = await dana.delete(f"/api/projects/{project['id']}", headers=csrf(dana))
        assert response.status_code == 204
        assert_problem(await dana.get(f"/api/projects/{project['id']}"), 404)
        for model in (Project, ProjectCredentials, TestRun, Step, Screenshot, Bug, RunEvent):
            count = await db.scalar(select(func.count()).select_from(model))
            assert count == 0, model.__tablename__

    async def test_deleting_twice_is_404(self, dana: AsyncClient) -> None:
        project = await create(dana)
        assert (
            await dana.delete(f"/api/projects/{project['id']}", headers=csrf(dana))
        ).status_code == 204
        assert_problem(await dana.delete(f"/api/projects/{project['id']}", headers=csrf(dana)), 404)


class TestConsent:
    async def test_records_who_and_when(self, dana: AsyncClient, db: AsyncSession) -> None:
        project = await create(dana)
        response = await consent(dana, project["id"])
        assert response.status_code == 200
        body = response.json()
        assert body["has_consent"] is True
        assert body["consent_confirmed_at"] is not None
        stored = await db.get(Project, uuid.UUID(project["id"]))
        user = await db.scalar(select(User))
        assert stored is not None
        assert user is not None
        assert stored.consent_confirmed_by == user.id

    @pytest.mark.parametrize(
        "body", [{"confirmed": False}, {}, {"confirmed": "yes"}, {"confirmed": 1}]
    )
    async def test_must_be_an_explicit_yes(self, dana: AsyncClient, body: dict[str, Any]) -> None:
        project = await create(dana)
        response = await dana.post(
            f"/api/projects/{project['id']}/consent", json=body, headers=csrf(dana)
        )
        assert_problem(response, 422)
        assert (await dana.get(f"/api/projects/{project['id']}")).json()["has_consent"] is False


class TestCredentials:
    async def test_database_holds_only_ciphertext(
        self, dana: AsyncClient, db: AsyncSession
    ) -> None:
        project = await create(dana)
        assert (await put_credentials(dana, project["id"])).status_code == 204
        raw = (
            await db.execute(text("SELECT username_enc, password_enc FROM project_credentials"))
        ).one()
        for column in raw:
            assert b"pw-s3cret!" not in column
            assert b"qa-user" not in column
            assert bytes(column).startswith(b"gAAAAA")  # Fernet token

    async def test_the_password_is_never_returned(self, dana: AsyncClient) -> None:
        project = await create(dana)
        put = await put_credentials(dana, project["id"])
        assert put.content == b""
        for response in (
            await dana.get(f"/api/projects/{project['id']}"),
            await dana.get("/api/projects"),
            await patch(dana, project["id"], name="x"),
            await consent(dana, project["id"]),
        ):
            assert "pw-s3cret!" not in response.text
            assert "password" not in response.text

    async def test_the_username_is_shown(self, dana: AsyncClient) -> None:
        project = await create(dana)
        await put_credentials(dana, project["id"])
        shown = (await dana.get(f"/api/projects/{project['id']}")).json()
        assert (shown["has_credentials"], shown["credentials_username"]) == (True, "qa-user")

    async def test_saving_again_replaces(self, dana: AsyncClient, db: AsyncSession) -> None:
        project = await create(dana)
        await put_credentials(dana, project["id"])
        await put_credentials(dana, project["id"], "other-user", "other-pw")
        shown = (await dana.get(f"/api/projects/{project['id']}")).json()
        assert shown["credentials_username"] == "other-user"
        assert await db.scalar(select(func.count()).select_from(ProjectCredentials)) == 1

    async def test_remove(self, dana: AsyncClient) -> None:
        project = await create(dana)
        await put_credentials(dana, project["id"])
        url = f"/api/projects/{project['id']}/credentials"
        assert (await dana.delete(url, headers=csrf(dana))).status_code == 204
        assert (await dana.delete(url, headers=csrf(dana))).status_code == 204  # idempotent
        shown = (await dana.get(f"/api/projects/{project['id']}")).json()
        assert (shown["has_credentials"], shown["credentials_username"]) == (False, None)

    @pytest.mark.parametrize(
        "body",
        [
            {"username": "", "password": "p"},
            {"username": "u", "password": ""},
            {"username": "u" * 201, "password": "p"},
            {"username": "u"},
            {"username": "u", "password": "p", "extra": 1},
        ],
    )
    async def test_invalid_credentials(self, dana: AsyncClient, body: dict[str, Any]) -> None:
        project = await create(dana)
        response = await dana.put(
            f"/api/projects/{project['id']}/credentials", json=body, headers=csrf(dana)
        )
        assert_problem(response, 422)

    async def test_a_new_key_first_still_reads_old_credentials(
        self, dana: AsyncClient, settings: Settings, passwords: Passwords, clock: Clock
    ) -> None:
        """Key rotation: CREDENTIALS_KEY="new,old" decrypts what the old key stored."""
        project = await create(dana)
        await put_credentials(dana, project["id"])
        rotated = settings.model_copy(
            update={"credentials_key": f"{Fernet.generate_key().decode()},{CREDENTIALS_KEY}"}
        )
        app = create_app(Settings(**rotated.model_dump()), passwords=passwords, clock=clock)
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as other,
        ):
            other.cookies = dana.cookies
            shown = (await other.get(f"/api/projects/{project['id']}")).json()
        assert shown["credentials_username"] == "qa-user"
