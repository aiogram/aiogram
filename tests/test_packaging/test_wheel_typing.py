"""The wheel's stubs type-check user code: mypy over ``tests/typing/test_views_ext.py`` against the
installed wheel, run from a directory outside the repository (B-10, 13 B10)."""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from .conftest import ROOT, single

wheel = single("*.whl")

NEGATIVE = """\
from typing import assert_type

from aiogram._core.views import User


def check(user: User) -> None:
    assert_type(user.mention_html(), int)
"""


def test_wheel_ships_the_views_stub():
    with zipfile.ZipFile(wheel) as archive:
        assert "aiogram/_core/views.pyi" in archive.namelist()


def test_assert_type_against_the_installed_wheel(tmp_path: Path):
    uv = shutil.which("uv")
    assert uv is not None
    venv = tmp_path / "venv"
    # the interpreter the wheel was built for (it is not abi3)
    subprocess.run([uv, "venv", "-q", "--python", sys.executable, str(venv)], check=True)
    python = venv / ("Scripts" if os.name == "nt" else "bin") / "python"
    # no dependencies: mypy silences errors inside installed packages, and the `_core` stubs
    # import only the stdlib
    subprocess.run(
        [uv, "pip", "install", "-q", "--no-deps", "--python", str(python), str(wheel)], check=True
    )
    work = tmp_path / "check"
    work.mkdir()
    shutil.copy(ROOT / "tests" / "typing" / "test_views_ext.py", work / "positive.py")
    (work / "negative.py").write_text(NEGATIVE)
    (work / "mypy.ini").write_text("[mypy]\nstrict = True\n")
    env = {k: v for k, v in os.environ.items() if k not in {"MYPYPATH", "PYTHONPATH"}}

    def mypy(*args: str) -> subprocess.CompletedProcess[str]:
        cmd = [
            sys.executable,
            "-m",
            "mypy",
            "--no-incremental",
            "--python-executable",
            str(python),
        ]
        return subprocess.run(
            [*cmd, *args], cwd=work, env=env, capture_output=True, text=True, check=False
        )

    positive = mypy("--verbose", "positive.py")
    assert positive.returncode == 0, positive.stdout + positive.stderr
    # the stub came from the venv, not from the checkout
    found = [line for line in positive.stderr.splitlines() if "views.pyi" in line]
    assert found, positive.stderr
    assert all(str(ROOT) not in line for line in found), found
    assert any(str(venv.resolve()) in line or str(venv) in line for line in found), found

    negative = mypy("negative.py")
    assert negative.returncode == 1, negative.stdout
    assert 'Expression is of type "str", not "int"' in negative.stdout
