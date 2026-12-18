import asyncio
import io

import pytest
from helpers import make_pdf
from starlette.testclient import TestClient

from pshare.server import MAX_FAILURES, caddy_config, create_app

TOKEN = "t" * 32
ADMIN = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "data", TOKEN)


def client(app):
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def start(app, tmp_path, password="Abc234"):
    pdf = make_pdf(tmp_path / "a.pdf").read_bytes()
    r = client(app).put(
        "/admin/session", headers=ADMIN, files={"pdf": ("a.pdf", pdf)}, data={"password": password}
    )
    assert r.status_code == 200, r.text
    return r.json()


def move(app, info, position):
    return client(app).post(
        "/admin/position", headers=ADMIN, json={"session": info["session"], "position": position}
    )


def viewer(app, password="Abc234"):
    c = client(app)
    r = c.post("/login", data={"password": password})
    assert r.status_code == 303
    return c


def test_requires_password(app, tmp_path):
    start(app, tmp_path)
    c = client(app)
    for path in ("/pages/1.webp", "/pages/1/thumb.webp", "/pages/1/links", "/events"):
        assert c.get(path).status_code == 401
    assert 'name="password"' in c.get("/").text
    assert c.post("/login", data={"password": "nope"}).status_code == 401
    assert "noindex" in c.get("/").headers["x-robots-tag"]


def test_password_tolerates_case_and_fullwidth(app, tmp_path):
    start(app, tmp_path)
    viewer(app, " ＡＢＣ２３４ ")


def test_unrevealed_pages_look_nonexistent(app, tmp_path):
    info = start(app, tmp_path)
    c = viewer(app)
    assert c.get("/pages/1.webp").headers["content-type"] == "image/webp"
    kinds = (".webp", "/thumb.webp", "/links")
    for kind in kinds:
        assert c.get(f"/pages/2{kind}").status_code == 404
        assert c.get(f"/pages/2{kind}").content == c.get(f"/pages/999{kind}").content
    assert move(app, info, 4).json()["revealed"] == 3
    for kind in kinds:
        assert c.get(f"/pages/3{kind}").status_code == 200
        assert c.get(f"/pages/4{kind}").status_code == 404
    assert move(app, info, 2).json()["revealed"] == 3
    assert move(app, info, 6).json()["revealed"] == 5
    assert move(app, info, 7).status_code == 400


def test_old_cookie_stops_working(app, tmp_path):
    info = start(app, tmp_path)
    c = viewer(app)
    start(app, tmp_path)
    assert c.get("/pages/1.webp").status_code == 401
    assert move(app, info, 3).status_code == 409
    c = viewer(app)
    assert client(app).delete("/admin/session", headers=ADMIN).status_code == 200
    assert c.get("/pages/1.webp").status_code == 401
    assert [p for p in (tmp_path / "data").iterdir()] == []


def test_survives_restart(app, tmp_path):
    info = start(app, tmp_path)
    move(app, info, 4)
    c = viewer(app)
    again = TestClient(create_app(tmp_path / "data", TOKEN), base_url="https://testserver")
    again.cookies = c.cookies
    assert again.get("/pages/3.webp").status_code == 200
    assert again.get("/pages/4.webp").status_code == 404


def test_bad_pdf_keeps_current_session(app, tmp_path):
    info = start(app, tmp_path)
    r = client(app).put(
        "/admin/session", headers=ADMIN,
        files={"pdf": ("a.pdf", io.BytesIO(b"broken"))}, data={"password": "x"},
    )
    assert r.status_code == 422
    assert client(app).get("/admin/session", headers=ADMIN).json()["session"] == info["session"]


def test_caddy_config():
    assert caddy_config({}) == "slides.example.com {\n\treverse_proxy 127.0.0.1:8765\n}"
    env = {"PSHARE_DOMAIN": "s.test", "PSHARE_HOST": "0.0.0.0", "PSHARE_PORT": "9000"}
    assert caddy_config(env) == "s.test {\n\treverse_proxy 127.0.0.1:9000\n}"
    assert "[::1]:8765" in caddy_config({"PSHARE_HOST": "::1"})


def test_admin_requires_token(app):
    c = client(app)
    for method, path in [("GET", "/admin/session"), ("PUT", "/admin/session"),
                         ("DELETE", "/admin/session"), ("POST", "/admin/position")]:
        assert c.request(method, path).status_code == 401
        assert c.request(method, path, headers={"Authorization": "Bearer x"}).status_code == 401


def test_login_rate_limit(app, tmp_path):
    start(app, tmp_path)
    c = client(app)
    for _ in range(MAX_FAILURES):
        assert c.post("/login", data={"password": "x"}).status_code == 401
    assert c.post("/login", data={"password": "x"}).status_code == 429


def test_events_stream(app, tmp_path):
    """TestClientは終わらない応答を扱えないため、ASGIを直接呼ぶ。"""
    info = start(app, tmp_path)
    cookie = viewer(app).cookies["pshare"]
    received = []

    async def scenario():
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
            "scheme": "https", "path": "/events", "raw_path": b"/events", "query_string": b"",
            "root_path": "", "headers": [(b"cookie", f"pshare={cookie}".encode())],
            "client": ("1.1.1.1", 1), "server": ("testserver", 443),
        }

        async def receive():
            await asyncio.Event().wait()

        async def send(message):
            received.append(message.get("body", b"").decode())

        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.sleep(0.1)
        from httpx import ASGITransport, AsyncClient
        async with AsyncClient(transport=ASGITransport(app), base_url="https://testserver") as a:
            await a.post("/admin/position", headers=ADMIN,
                         json={"session": info["session"], "position": 3})
            await asyncio.sleep(0.1)
            await a.delete("/admin/session", headers=ADMIN)
        await asyncio.wait_for(task, 2)

    asyncio.run(scenario())
    text = "".join(received)
    assert text.index('{"revealed": 1}') < text.index('{"revealed": 2}') < text.index("event: ended")
