# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from cocotb_tools.runner import get_runner

pytestmark = [
    pytest.mark.simulator_required,
    pytest.mark.skipif(os.getenv("SIM") != "verilator", reason="Verilator only"),
]

tests_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(tests_dir / "test_cases" / "test_verilator_finish"))


def build(build_dir, build_args=()):
    runner = get_runner("verilator")
    runner.build(
        sources=[tests_dir / "designs" / "verilator_finish" / "top.sv"],
        hdl_toplevel="top",
        build_dir=build_dir,
        build_args=build_args,
        timescale=("1ns", "1ps"),
    )
    return runner


def run(runner, log_file, test_args=()):
    runner.test(
        hdl_toplevel="top",
        test_module="write_then_finish",
        test_args=test_args,
        timescale=("1ns", "1ps"),
        log_file=log_file,
    )


def test_debug_is_runtime_switch(tmp_path):
    runner = build(tmp_path, build_args=["-CFLAGS", "-DVL_DEBUG"])

    run(runner, tmp_path / "default.log")
    assert "Verilated::debug is on" not in (tmp_path / "default.log").read_text()

    run(runner, tmp_path / "debug.log", test_args=["--debug"])
    assert "Verilated::debug is on" in (tmp_path / "debug.log").read_text()


def test_debug_requires_debug_build(tmp_path):
    runner = build(tmp_path)

    with pytest.raises((RuntimeError, SystemExit)):
        run(runner, tmp_path / "debug.log", test_args=["--debug"])
    assert "Error: --debug requires" in (tmp_path / "debug.log").read_text()
