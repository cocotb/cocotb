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
sys.path.insert(0, str(tests_dir / "test_cases" / "test_verilator_reserved_word"))


def test_reserved_word_port(tmp_path):
    """A port named after a C++ keyword is usable when SYMRSVDWORD is disabled."""
    runner = get_runner("verilator")
    runner.build(
        sources=[tests_dir / "designs" / "verilator_reserved_word" / "top.sv"],
        hdl_toplevel="top",
        build_dir=tmp_path,
        build_args=["-Wno-SYMRSVDWORD"],
        timescale=("1ns", "1ps"),
    )
    runner.test(
        hdl_toplevel="top",
        test_module="drive_reserved_word_port",
        build_dir=tmp_path,
        timescale=("1ns", "1ps"),
    )
