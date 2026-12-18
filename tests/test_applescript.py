import shutil
import subprocess
from pathlib import Path

import pytest

from pshare import powerpoint


@pytest.mark.skipif(
    not shutil.which("osacompile") or not Path("/Applications/Microsoft PowerPoint.app").exists(),
    reason="PowerPointの入ったMacが必要",
)
@pytest.mark.parametrize("script", [powerpoint._SHOW, powerpoint._PRESENTATION])
def test_scripts_compile(script, tmp_path):
    """AppleScriptの用語と変数名の衝突を検出する。PowerPointは操作しない。"""
    r = subprocess.run(
        ["osacompile", "-o", str(tmp_path / "a.scpt"), "-"],
        input=script, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
