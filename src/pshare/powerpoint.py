"""AppleScriptでPowerPoint for Macの発表状態を読む。読み取りだけで、操作はしない。"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass


class PowerPointError(RuntimeError):
    pass


@dataclass(frozen=True)
class Show:
    """スライドショーの現在の状態。

    done は最後のスライドの後の終了画面。slide は番号を取得できないとき None。
    """

    presentation: str
    slide: int | None
    done: bool


@dataclass(frozen=True)
class Presentation:
    name: str
    hidden: list[bool]


# 起動していないPowerPointを勝手に起動しないよう、最初に起動状態を確かめる
_GUARD = 'if application "Microsoft PowerPoint" is not running then return "none"\n'

_SHOW = _GUARD + """
tell application "Microsoft PowerPoint"
    if (count of slide show windows) is 0 then return "none"
    set showWindow to slide show window 1
    set showView to slideshow view of showWindow
    set fileName to name of presentation of showWindow
    set showState to "running"
    try
        if (slide state of showView) is slide show state done then set showState to "done"
    end try
    set slideNo to 0
    try
        set slideNo to slide index of slide of showView
    end try
    return showState & tab & slideNo & tab & fileName
end tell
"""

_PRESENTATION = _GUARD + """
tell application "Microsoft PowerPoint"
    if (count of presentations) is 0 then return "none"
    if (count of slide show windows) is 0 then
        set pres to active presentation
    else
        set pres to presentation of slide show window 1
    end if
    set hiddenFlags to ""
    repeat with slideNo from 1 to count of slides of pres
        if hidden of slide show transition of slide slideNo of pres then
            set hiddenFlags to hiddenFlags & "1"
        else
            set hiddenFlags to hiddenFlags & "0"
        end if
    end repeat
    return hiddenFlags & tab & (name of pres)
end tell
"""


def _run(script: str, timeout: float) -> str | None:
    try:
        r = subprocess.run(
            ["osascript", "-"], input=script, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise PowerPointError(
            "PowerPointが応答しません。許可を求めるダイアログや、"
            "PowerPointの確認画面が開いていないか見てください"
        ) from None
    if r.returncode != 0:
        message = r.stderr.strip()
        if "-1743" in message:
            message = (
                "PowerPointの操作が許可されていません。システム設定 > プライバシーとセキュリティ > "
                "オートメーション で、お使いのターミナルにPowerPointを許可してください"
            )
        raise PowerPointError(message)
    out = r.stdout.rstrip("\n")
    return None if out == "none" else out


def current_show(timeout: float = 5) -> Show | None:
    out = _run(_SHOW, timeout)
    if out is None:
        return None
    return _parse_show(out)


def _parse_show(out: str) -> Show:
    try:
        state, index, name = out.split("\t", 2)
    except ValueError:
        raise PowerPointError(f"PowerPointの応答を解釈できません: {out!r}") from None
    # 終了画面ではスライドがなく、番号が "missing value" になる
    slide = int(index) if index.isdecimal() else 0
    return Show(name, slide or None, state == "done")


def open_presentation(timeout: float = 60) -> Presentation | None:
    """スライドショー中ならそのファイル、そうでなければ最前面のファイル。"""
    out = _run(_PRESENTATION, timeout)
    if out is None:
        return None
    flags, name = out.split("\t", 1)
    return Presentation(name, [c == "1" for c in flags])
