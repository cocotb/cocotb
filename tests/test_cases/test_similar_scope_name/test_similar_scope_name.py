# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
"""Test for issue #2255: a scope whose name starts another scope is returned instead."""

from __future__ import annotations

import cocotb
from cocotb_tools.sim_versions import VerilatorVersion


@cocotb.test
@cocotb.xfail(
    cocotb.SIM_NAME.lower().startswith("ghdl"),
    reason="GHDL is unable to access signals in generate loops (gh-2594)",
    raises=AssertionError,
)
@cocotb.xfail(
    "vcs" in cocotb.SIM_NAME.lower(),
    reason="VCS is unable to access signals in generate loops",
    raises=AttributeError,
)
@cocotb.xfail(
    cocotb.SIM_NAME.lower().startswith("verilator")
    and VerilatorVersion(cocotb.SIM_VERSION) < VerilatorVersion("5.055"),
    reason="These scopes rely on implicit genvar localparams added in Verilator 5.055",
    raises=AttributeError,
)
async def test_distinct_generates(dut):
    assert len(dut.foobar) == 10
    assert len(dut.foo) == 6
