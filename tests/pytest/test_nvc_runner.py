# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

from subprocess import CompletedProcess
from unittest.mock import Mock, call

import pytest

from cocotb_tools import runner as runner_module
from cocotb_tools.runner import Nvc


@pytest.fixture
def nvc_runner(monkeypatch):
    version_cmd = ["nvc", "--version"]
    run = Mock(return_value=CompletedProcess(version_cmd, 0, stdout="nvc 1.15.0\n"))
    with monkeypatch.context() as patch:
        patch.setattr(runner_module.shutil, "which", lambda name: "/stub/nvc")
        patch.setattr(runner_module.subprocess, "run", run)
        runner = Nvc()
    assert run.call_args.args == (version_cmd,)
    monkeypatch.setattr(runner, "_execute", Mock())
    return runner


def test_nvc_analysis_command(tmp_path, nvc_runner):
    runner = nvc_runner
    source = tmp_path / "design.vhd"
    build_args = ["--std=2008"]
    runner.build(
        sources=[source],
        build_args=build_args,
        analysis_args=["--relaxed", "--check-synthesis"],
        build_dir=tmp_path,
    )
    runner.build(sources=[source], build_args=build_args, build_dir=tmp_path)

    command_prefix = ["nvc", "--work=top", "-L", str(tmp_path), "--std=2008", "-a"]
    assert runner._execute.call_args_list == [
        call(
            [[*command_prefix, "--relaxed", "--check-synthesis", str(source)]],
            cwd=tmp_path,
        ),
        call([[*command_prefix, str(source)]], cwd=tmp_path),
    ]


def test_nvc_build_warning_points_at_the_caller(tmp_path, nvc_runner):
    with pytest.warns(DeprecationWarning, match="vhdl_sources") as record:
        nvc_runner.build(vhdl_sources=[tmp_path / "design.vhd"], build_dir=tmp_path)
    assert [warning.filename for warning in record] == [__file__]
