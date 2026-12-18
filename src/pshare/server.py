"""聴衆への配信と、発表者用の管理API。"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
import unicodedata
from collections import deque
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    StreamingResponse,
)
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import deck
from .reveal import next_revealed

STATIC = Path(__file__).parent / "static"
COOKIE = "pshare"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = "8765"
PING_SECONDS = 15
MAX_FAILURES = 60  # 1 IPあたり毎分。会場Wi-Fiでは全員が同じIPになるため緩くしている


def normalize_password(value: str) -> str:
    """全角入力やスマートフォンの自動大文字化を吸収する。"""
    return unicodedata.normalize("NFKC", value).strip().casefold()


@dataclass
class Session:
    id: str
    password: str
    viewer_token: str
    page_count: int
    revealed: int = 1
    position: int = 1


class Store:
    """発表1件分の状態。data/session.json が正本で、再起動時に復元する。"""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.root.chmod(0o700)
        self.file = root / "session.json"
        self.session: Session | None = None
        if self.file.exists():
            self.session = Session(**json.loads(self.file.read_text("utf-8")))
        self._remove_stale()
        self._watchers: set[asyncio.Event] = set()

    def _remove_stale(self) -> None:
        keep = self.session.id if self.session else None
        for child in self.root.iterdir():
            if child.is_dir() and child.name != keep:
                shutil.rmtree(child, ignore_errors=True)

    def _save(self) -> None:
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(self.session), f, ensure_ascii=False)
        tmp.replace(self.file)

    def _notify(self) -> None:
        for event in self._watchers:
            event.set()

    @contextlib.contextmanager
    def watch(self):
        event = asyncio.Event()
        self._watchers.add(event)
        try:
            yield event
        finally:
            self._watchers.discard(event)

    def pages(self) -> Path:
        return self.root / self.session.id

    def replace(self, session: Session) -> None:
        self.session = session
        self._save()
        self._remove_stale()
        self._notify()

    def move(self, position: int) -> None:
        s = self.session
        s.position = position
        s.revealed = next_revealed(s.revealed, position, s.page_count)
        self._save()
        self._notify()

    def end(self) -> None:
        self.session = None
        self.file.unlink(missing_ok=True)
        self._remove_stale()
        self._notify()


class FailureLimiter:
    def __init__(self, limit: int = MAX_FAILURES, window: float = 60):
        self.limit, self.window = limit, window
        self.failures: dict[str, deque[float]] = {}

    def _recent(self, ip: str) -> deque[float]:
        now = time.monotonic()
        entries = self.failures.get(ip, deque())
        while entries and now - entries[0] > self.window:
            entries.popleft()
        if not entries:
            self.failures.pop(ip, None)
        return entries

    def blocked(self, ip: str) -> bool:
        return len(self._recent(ip)) >= self.limit

    def record(self, ip: str) -> None:
        entries = self._recent(ip)
        entries.append(time.monotonic())
        self.failures[ip] = entries
        if len(self.failures) > 10_000:
            self.failures = {k: v for k in list(self.failures) if (v := self._recent(k))}


class SecurityHeaders:
    HEADERS = [
        (b"x-robots-tag", b"noindex, nofollow, noarchive"),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
        (b"content-security-policy", b"default-src 'self'; frame-ancestors 'none'; base-uri 'none'"),
    ]

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def wrapped(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *self.HEADERS]
            await send(message)

        await self.app(scope, receive, wrapped)


def create_app(data: Path, token: str, secure_cookie: bool = True) -> Starlette:
    store = Store(data)
    limiter = FailureLimiter()
    upload_lock = asyncio.Lock()
    login_html = (STATIC / "login.html").read_text("utf-8")
    viewer_html = (STATIC / "viewer.html").read_text("utf-8")

    def same(a: str, b: str) -> bool:
        return hmac.compare_digest(a.encode(), b.encode())

    def is_viewer(request: Request) -> bool:
        return store.session is not None and same(
            request.cookies.get(COOKIE, ""), store.session.viewer_token
        )

    def login_page(message: str = "", status: int = 200) -> HTMLResponse:
        return HTMLResponse(
            login_html.replace("{{message}}", message), status, {"Cache-Control": "no-store"}
        )

    def denied(status: int, message: str) -> JSONResponse:
        return JSONResponse({"error": message}, status, {"Cache-Control": "no-store"})

    # ---- 聴衆向け ----

    async def index(request: Request):
        if is_viewer(request):
            html = viewer_html.replace("{{session}}", store.session.id)
            return HTMLResponse(html, headers={"Cache-Control": "no-store"})
        return login_page("" if store.session else "現在公開中の発表はありません。")

    async def login(request: Request):
        ip = request.client.host if request.client else "?"
        if store.session is None:
            return login_page("現在公開中の発表はありません。", 404)
        if limiter.blocked(ip):
            return login_page("試行回数が多すぎます。1分ほど待ってからお試しください。", 429)
        form = await request.form(max_files=0, max_fields=5)
        session = store.session
        if session is None or not same(
            normalize_password(str(form.get("password", ""))), normalize_password(session.password)
        ):
            limiter.record(ip)
            return login_page("パスワードが違います。", 401)
        response = RedirectResponse("/", 303)
        response.set_cookie(
            COOKIE, session.viewer_token, max_age=7 * 86400,
            httponly=True, secure=secure_cookie, samesite="lax",
        )
        return response

    async def events(request: Request):
        if not is_viewer(request):
            return denied(401, "unauthorized")
        session_id = store.session.id

        async def stream():
            with store.watch() as changed:
                yield "retry: 2000\n\n"
                while store.session is not None and store.session.id == session_id:
                    changed.clear()
                    state = json.dumps({"revealed": store.session.revealed})
                    yield f"event: state\ndata: {state}\n\n"
                    while True:
                        try:
                            await asyncio.wait_for(changed.wait(), PING_SECONDS)
                            break
                        except TimeoutError:
                            yield "event: ping\ndata: {}\n\n"
                yield "event: ended\ndata: {}\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    def page_file(suffix: str):
        async def endpoint(request: Request):
            if not is_viewer(request):
                return denied(401, "unauthorized")
            n = request.path_params["n"]
            if not 1 <= n <= store.session.revealed:
                return denied(404, "not found")
            return FileResponse(
                store.pages() / f"{n}{suffix}",
                headers={"Cache-Control": "private, max-age=3600"},
            )

        return endpoint

    async def robots(request: Request):
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    # ---- 発表者向け ----

    def admin(handler):
        async def endpoint(request: Request):
            if not same(request.headers.get("authorization", ""), f"Bearer {token}"):
                return denied(401, "トークンが違います")
            return await handler(request)

        return endpoint

    def describe() -> JSONResponse:
        s = store.session
        if s is None:
            return denied(404, "公開中の発表はありません")
        return JSONResponse(
            {"session": s.id, "page_count": s.page_count, "revealed": s.revealed,
             "position": s.position, "password": s.password},
            headers={"Cache-Control": "no-store"},
        )

    @admin
    async def get_session(request: Request):
        return describe()

    @admin
    async def put_session(request: Request):
        form = await request.form(max_files=1, max_fields=5)
        upload, password = form.get("pdf"), form.get("password")
        if not hasattr(upload, "file") or not isinstance(password, str):
            return denied(400, "pdf と password が必要です")
        if not normalize_password(password):
            return denied(400, "パスワードが空です")
        async with upload_lock:
            session_id = secrets.token_hex(8)
            out = store.root / session_id
            out.mkdir(mode=0o700)

            def convert() -> int:
                # PDF原本は変換が済んだら残さない
                with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
                    shutil.copyfileobj(upload.file, tmp)
                    tmp.flush()
                    return deck.build(Path(tmp.name), out)

            try:
                count = await run_in_threadpool(convert)
            except Exception as e:
                shutil.rmtree(out, ignore_errors=True)
                return denied(422, f"PDFを変換できませんでした: {e}")
            store.replace(Session(session_id, password, secrets.token_urlsafe(32), count))
        return describe()

    @admin
    async def post_position(request: Request):
        try:
            body = await request.json()
            session_id, position = body["session"], body["position"]
        except (ValueError, KeyError, TypeError):
            return denied(400, "session と position が必要です")
        if type(position) is not int or position < 1:
            return denied(400, "position は1以上の整数です")
        if store.session is None or store.session.id != session_id:
            return denied(409, "この発表はすでに終了しています")
        if position > store.session.page_count + 1:
            return denied(400, "position がページ数を超えています")
        store.move(position)
        return describe()

    @admin
    async def delete_session(request: Request):
        store.end()
        return JSONResponse({"ended": True})

    return Starlette(
        routes=[
            Route("/", index),
            Route("/login", login, methods=["POST"]),
            Route("/events", events),
            Route("/pages/{n:int}.webp", page_file(".webp")),
            Route("/pages/{n:int}/thumb.webp", page_file(".thumb.webp")),
            Route("/pages/{n:int}/links", page_file(".json")),
            Route("/robots.txt", robots),
            Route("/admin/session", get_session, methods=["GET"]),
            Route("/admin/session", put_session, methods=["PUT"]),
            Route("/admin/session", delete_session, methods=["DELETE"]),
            Route("/admin/position", post_position, methods=["POST"]),
            Mount("/static", StaticFiles(directory=STATIC)),
        ],
        middleware=[Middleware(SecurityHeaders)],
    )


def caddy_config(env: Mapping[str, str]) -> str:
    """Caddyfileにそのまま貼り付けられる設定。"""
    domain = env.get("PSHARE_DOMAIN") or "slides.example.com"
    host = env.get("PSHARE_HOST") or DEFAULT_HOST
    if host in ("0.0.0.0", "::"):  # 全アドレスで待ち受ける指定は、転送先には使えない
        host = DEFAULT_HOST
    if ":" in host:
        host = f"[{host}]"
    return f"{domain} {{\n\treverse_proxy {host}:{env.get('PSHARE_PORT') or DEFAULT_PORT}\n}}"


def main() -> None:
    if sys.argv[1:] == ["caddy"]:
        print(caddy_config(os.environ))
        return
    if sys.argv[1:]:
        raise SystemExit("使い方: pshare-server [caddy]")

    import uvicorn

    token = os.environ.get("PSHARE_TOKEN", "")
    if len(token) < 16:
        raise SystemExit("環境変数 PSHARE_TOKEN に16文字以上のトークンを設定してください")
    app = create_app(
        Path(os.environ.get("PSHARE_DATA", "data")),
        token,
        secure_cookie=os.environ.get("PSHARE_INSECURE_COOKIE") != "1",
    )
    uvicorn.run(
        app,
        host=os.environ.get("PSHARE_HOST") or DEFAULT_HOST,
        port=int(os.environ.get("PSHARE_PORT") or DEFAULT_PORT),
        timeout_graceful_shutdown=2,  # SSE接続が残っていても終了できるように
    )


if __name__ == "__main__":
    main()
