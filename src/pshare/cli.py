"""発表者用コマンド。"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import threading
import time
import tomllib
from pathlib import Path

import httpx

from . import deck, powerpoint
from .tracker import Tracker

CONFIG = Path.home() / ".config" / "pshare" / "config.toml"
POLL_SECONDS = 0.5
# 聞き間違い・見間違いの起きやすい文字（0/o, 1/l/i など）を除いている
PASSWORD_CHARS = "abcdefghjkmnpqrstuvwxyz23456789"


def fail(message: str):
    raise SystemExit(f"エラー: {message}")


class Api:
    def __init__(self):
        config = tomllib.loads(CONFIG.read_text("utf-8")) if CONFIG.exists() else {}
        self.url = (os.environ.get("PSHARE_URL") or config.get("url") or "").rstrip("/")
        token = os.environ.get("PSHARE_TOKEN") or config.get("token")
        if not self.url or not token:
            fail(f"{CONFIG} に url と token を設定してください（環境変数 PSHARE_URL, PSHARE_TOKEN でも可）")
        self.http = httpx.Client(
            base_url=self.url, headers={"Authorization": f"Bearer {token}"}, timeout=5
        )

    def call(self, method: str, path: str, **kwargs) -> dict:
        try:
            r = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            fail(f"サーバーに接続できません: {e}")
        if r.is_error:
            fail(error_text(r))
        return r.json()


def error_text(r: httpx.Response) -> str:
    try:
        return r.json()["error"]
    except (ValueError, KeyError, TypeError):
        return f"サーバーが {r.status_code} を返しました"


class Sender(threading.Thread):
    """最新の位置だけを、届くまで送り続ける。通信が詰まっても監視側を止めない。"""

    def __init__(self, api: Api, session: str):
        super().__init__(daemon=True)
        self.api, self.session = api, session
        self.cond = threading.Condition()
        self.target: int | None = None
        self.closed = threading.Event()

    def send(self, position: int) -> None:
        with self.cond:
            # 公開範囲は縮まないので、未送信の位置より手前へ戻っても上書きしない
            if self.target is None or position > self.target:
                self.target = position
                self.cond.notify()

    def run(self) -> None:
        done = 0
        offline = False
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.target is not None and self.target > done)
                position = self.target
            try:
                r = self.api.http.post(
                    "/admin/position", json={"session": self.session, "position": position}
                )
                if r.status_code == 409:
                    log("公開が終了したので、監視を終えます")
                    self.closed.set()
                    return
                if r.is_error:
                    raise RuntimeError(error_text(r))
                revealed = r.json()["revealed"]
            except (httpx.HTTPError, RuntimeError, ValueError) as e:
                if not offline:
                    log(f"送信できません。再送を続けます: {e}")
                offline = True
                time.sleep(1)
                continue
            if offline:
                log("送信が復旧しました")
            offline = False
            done = position
            log(f"{revealed}ページ目まで公開中")


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def prepare_tracker(page_count: int) -> Tracker:
    try:
        presentation = powerpoint.open_presentation()
    except powerpoint.PowerPointError as e:
        fail(str(e))
    if presentation is None:
        fail("発表するファイルをPowerPointで開いてから実行してください")
    try:
        tracker = Tracker(presentation, page_count)
    except ValueError as e:
        fail(f"「{presentation.name}」: {e}")
    print(f"PowerPoint: {presentation.name}（PDF {page_count}ページと照合済み）")
    hidden = [str(i) for i, h in enumerate(presentation.hidden, 1) if h]
    if hidden and page_count == len(presentation.hidden):
        print(f"注意: 非表示スライド（{', '.join(hidden)}枚目）がPDFに含まれています。"
              "そこを通過すると聴衆に公開されます。")
    return tracker


def watch(api: Api, info: dict, tracker: Tracker) -> None:
    sender = Sender(api, info["session"])
    sender.start()
    log("監視を始めました。Ctrl+C で監視だけを止めます（公開は続きます）")
    last_error = None
    other = None
    try:
        while not sender.closed.is_set():
            try:
                show = powerpoint.current_show()
                if last_error:
                    log("PowerPointの監視が復旧しました")
                last_error = None
            except powerpoint.PowerPointError as e:
                if str(e) != last_error:
                    log(f"PowerPointを確認できません: {e}")
                last_error = str(e)
                time.sleep(POLL_SECONDS)
                continue
            if show and show.presentation != tracker.name:
                if show.presentation != other:
                    log(f"別のファイル「{show.presentation}」の発表中なので無視します")
                other = show.presentation
            else:
                other = None
            position = tracker.observe(show)
            if position is not None:
                sender.send(position)
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\n監視を止めました。公開は続いています。"
              "\n  監視を再開: pshare resume\n  公開を終了: pshare stop")


def show_access(api: Api, password: str) -> None:
    line = "=" * 48
    print(f"\n{line}\n  URL        : {api.url}\n  パスワード : {password}\n{line}\n")


def load_links(pdf: Path) -> list[list[dict]]:
    if not pdf.is_file():
        fail(f"{pdf} が見つかりません")
    try:
        return deck.extract_links(pdf)
    except Exception as e:
        fail(f"PDFを読み取れません: {e}")


def cmd_check(args) -> None:
    links = load_links(args.pdf)
    print(f"{args.pdf.name}: {len(links)}ページ、リンク{sum(map(len, links))}件")
    for n, page in enumerate(links, 1):
        for link in page:
            print(f"  {n}ページ目: {link.get('url') or str(link['page']) + 'ページ目へ移動'}")
    if not any(links):
        print("リンクがありません。元のスライドにリンクがある場合は、"
              "PDFの書き出し設定を変えてください（READMEを参照）。")
    prepare_tracker(len(links))


def cmd_start(args) -> None:
    api = Api()
    links = load_links(args.pdf)
    tracker = prepare_tracker(len(links))
    print(f"リンク: {sum(map(len, links))}件")
    password = args.password or "".join(secrets.choice(PASSWORD_CHARS) for _ in range(6))
    print("アップロードして変換しています…", flush=True)
    with args.pdf.open("rb") as f:
        info = api.call(
            "PUT", "/admin/session",
            files={"pdf": ("deck.pdf", f, "application/pdf")},
            data={"password": password},
            timeout=httpx.Timeout(900, connect=10),
        )
    show_access(api, password)
    watch(api, info, tracker)


def cmd_resume(args) -> None:
    api = Api()
    info = api.call("GET", "/admin/session")
    tracker = prepare_tracker(info["page_count"])
    show_access(api, info["password"])
    log(f"{info['revealed']}ページ目まで公開中")
    watch(api, info, tracker)


def cmd_goto(args) -> None:
    api = Api()
    info = api.call("GET", "/admin/session")
    end = info["page_count"] + 1
    try:
        position = end if args.page == "end" else int(args.page)
    except ValueError:
        fail("ページ番号か end を指定してください")
    info = api.call(
        "POST", "/admin/position", json={"session": info["session"], "position": position}
    )
    print(f"{info['revealed']}ページ目まで公開中（全{info['page_count']}ページ）")


def cmd_stop(args) -> None:
    Api().call("DELETE", "/admin/session")
    print("公開を終了し、サーバー上のスライドを削除しました")


def main() -> None:
    parser = argparse.ArgumentParser(prog="pshare", description=__doc__)
    sub = parser.add_subparsers(required=True, metavar="コマンド")
    p = sub.add_parser("check", help="PDFのリンクと、PowerPointとの枚数の一致を確認する")
    p.add_argument("pdf", type=Path)
    p.set_defaults(run=cmd_check)
    p = sub.add_parser("start", help="公開を始めて、スライドショーに同期する")
    p.add_argument("pdf", type=Path)
    p.add_argument("--password", help="省略時は6文字を自動生成")
    p.set_defaults(run=cmd_start)
    p = sub.add_parser("resume", help="公開中の発表の監視を再開する")
    p.set_defaults(run=cmd_resume)
    p = sub.add_parser("goto", help="現在のページを手動で指定する（1つ前まで公開。end で全部公開）")
    p.add_argument("page")
    p.set_defaults(run=cmd_goto)
    p = sub.add_parser("stop", help="公開を終了して、サーバー上のスライドを削除する")
    p.set_defaults(run=cmd_stop)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    sys.exit(main())
