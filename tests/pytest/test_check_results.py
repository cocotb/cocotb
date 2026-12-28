# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from cocotb_tools.check_results import get_results


def _write_results(path: Path, *, failures: int, errors: int = 0) -> None:
    total = max(failures + errors, 1)
    cases = "".join(
        f'<testcase name="f{i}"><failure /></testcase>' for i in range(failures)
    ) + "".join(f'<testcase name="e{i}"><error /></testcase>' for i in range(errors))
    path.write_text(
        f'<testsuites><testsuite name="s" tests="{total}" failures="{failures}" '
        f'errors="{errors}">{cases}</testsuite></testsuites>',
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    ("failures", "errors", "expected_rc"),
    [
        (0, 0, 0),
        (1, 0, 1),
        (256, 0, 1),
        (255, 1, 1),
        (512, 0, 1),
    ],
)
def test_check_results_exit_status_does_not_wrap(
    tmp_path: Path, failures: int, errors: int, expected_rc: int
) -> None:
    results = tmp_path / "results.xml"
    _write_results(results, failures=failures, errors=errors)

    assert get_results(results)[1] == failures + errors

    env = dict(os.environ)
    src = str(Path(__file__).resolve().parents[2] / "src")
    env["PYTHONPATH"] = (
        f"{src}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src
    )
    proc = subprocess.run(
        [sys.executable, "-m", "cocotb_tools.check_results", str(results)],
        env=env,
        check=False,
    )
    assert proc.returncode == expected_rc


def test_check_results_missing_file_returns_nonzero(tmp_path: Path) -> None:
    env = dict(os.environ)
    src = str(Path(__file__).resolve().parents[2] / "src")
    env["PYTHONPATH"] = (
        f"{src}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "cocotb_tools.check_results",
            str(tmp_path / "missing.xml"),
        ],
        env=env,
        check=False,
    )
    assert proc.returncode == 1
