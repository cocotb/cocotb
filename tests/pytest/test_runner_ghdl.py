# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

from pathlib import Path

import pytest

from cocotb_tools.runner import Ghdl

RESULTS = '<testsuites><testsuite tests="1" failures="0" errors="0"/></testsuites>'


@pytest.fixture
def ghdl_commands(monkeypatch):
    commands = []

    def execute(self, cmds, cwd):
        commands.extend(cmds)
        if "COCOTB_RESULTS_FILE" in self.env:
            Path(self.env["COCOTB_RESULTS_FILE"]).write_text(RESULTS)

    monkeypatch.delenv("SIM_CMD_PREFIX", raising=False)
    monkeypatch.setattr(Ghdl, "_simulator_in_path", lambda self: None)
    monkeypatch.setattr(Ghdl, "_execute", execute)
    return commands


def run(version, tmp_path, monkeypatch, build_toplevel="top", test_toplevel="top"):
    monkeypatch.setattr(Ghdl, "_version", version)
    runner = Ghdl()
    runner.build(
        sources=[tmp_path / "top.vhdl"],
        hdl_toplevel=build_toplevel,
        build_args=["--std=08"],
        build_dir=tmp_path / "build",
    )
    runner.test(
        hdl_toplevel=test_toplevel,
        test_module="test_top",
        gpi_interfaces=["vpi"],
        test_args=["--std=08"],
        build_dir=tmp_path / "build",
        test_dir=tmp_path / "test",
    )


@pytest.mark.parametrize(
    "version",
    [
        "mcode code generator",
        "static elaboration, mcode JIT code generator",
        "static elaboration, LLVM JIT code generator",
    ],
)
def test_ghdl_commands_jit(version, tmp_path, monkeypatch, ghdl_commands):
    run(version, tmp_path, monkeypatch)
    build_dir = tmp_path / "build"
    analyze, make, test = ghdl_commands
    assert analyze[:5] == [
        "ghdl",
        "-i",
        "--work=top",
        "--std=08",
        f"--workdir={build_dir}",
    ]
    assert make == [
        "ghdl",
        "-m",
        "--work=top",
        "--std=08",
        f"--workdir={build_dir}",
        f"-P{build_dir}",
        "top",
    ]
    assert test[:2] == ["ghdl", "-r"]
    assert test[2:7] == [
        "--work=top",
        "--std=08",
        f"--workdir={build_dir}",
        f"-P{build_dir}",
        "top",
    ]
    assert test[7].startswith("--vpi=")


@pytest.mark.parametrize(
    "version",
    [
        "llvm code generator",
        "llvm 21.1.8 code generator",
        "GCC back-end code generator",
        "GCC 14.2.0 code generator",
    ],
)
@pytest.mark.parametrize(
    "build_toplevel, test_toplevel",
    [("top", "top"), ("Top", "TOP"), ("top", "top.top"), ("top.top", "top")],
)
def test_ghdl_commands_executable(
    version, build_toplevel, test_toplevel, tmp_path, monkeypatch, ghdl_commands
):
    run(version, tmp_path, monkeypatch, build_toplevel, test_toplevel)
    build_dir = tmp_path / "build"
    executable = str(build_dir / "top")
    analyze, make, test = ghdl_commands
    assert analyze[:5] == [
        "ghdl",
        "-i",
        "--work=top",
        "--std=08",
        f"--workdir={build_dir}",
    ]
    assert make == [
        "ghdl",
        "-m",
        "--work=top",
        "--std=08",
        f"--workdir={build_dir}",
        f"-P{build_dir}",
        "-o",
        executable,
        build_toplevel,
    ]
    assert test[0] == executable
    assert test[1].startswith("--vpi=")
    assert "--std=08" not in test
