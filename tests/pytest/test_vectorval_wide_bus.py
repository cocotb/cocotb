# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cocotb_tools.runner import get_runner

pytestmark = [
    pytest.mark.simulator_required,
]

SV_DUT = """\
`timescale 1ns/1ps
module wide_bus_dut (
    input  logic               clk,
    input  logic        [32:0] in_33,
    output logic        [32:0] out_33,
    input  logic        [64:0] in_65,
    output logic        [64:0] out_65,
    input  logic        [99:0] in_100,
    output logic        [99:0] out_100,
    input  logic signed [63:0] in_s64,
    output logic signed [63:0] out_s64,
    input  logic       [511:0] in_512,
    output logic       [511:0] out_512,
    input  logic      [1023:0] in_1024,
    output logic      [1023:0] out_1024,
    input  logic      [4159:0] in_4160,
    output logic      [4159:0] out_4160
);
    always_ff @(posedge clk) begin
        out_33   <= in_33;
        out_65   <= in_65;
        out_100  <= in_100;
        out_s64  <= -in_s64;
        out_512  <= in_512;
        out_1024 <= in_1024;
        out_4160 <= in_4160;
    end
endmodule
"""

COCOTB_TEST = """\
from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.types import LogicArray


@cocotb.test()
async def test_vectorval_wide_bus_roundtrip(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())

    # Verify RisingEdge and FallingEdge (vpiScalarVal path in VpiValueCbHdl)
    await RisingEdge(dut.clk)
    assert int(dut.clk.value) == 1
    await FallingEdge(dut.clk)
    assert int(dut.clk.value) == 0

    # Non-32-multiple widths (33b, 65b, 100b), wide buses (512b, 1024b),
    # and >4096b heap-fallback width (4160b).
    cases = [
        ("in_33", "out_33", 33),
        ("in_65", "out_65", 65),
        ("in_100", "out_100", 100),
        ("in_512", "out_512", 512),
        ("in_1024", "out_1024", 1024),
        ("in_4160", "out_4160", 4160),
    ]

    for in_name, out_name, width in cases:
        sig_in = getattr(dut, in_name)
        sig_out = getattr(dut, out_name)
        mask = (1 << width) - 1
        patterns = [
            0,
            1,
            mask,
            1 << (width - 1),
            int("A5" * ((width + 7) // 8), 16) & mask,
            -1,
            -(1 << (width - 1)),
        ]
        for val in patterns:
            expected_u = val & mask
            sig_in.value = val
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            got_la = sig_out.value
            got_u = got_la.to_unsigned()
            assert got_u == expected_u, f"{out_name} width={width}: got {got_u:#x} != {expected_u:#x}"
            assert got_u.bit_length() <= width
            assert int(got_la) == expected_u
            # Cross-check binary string representation against raw binstr
            assert str(got_la) == sig_out._handle.get_signal_val_binstr()
            # LogicArray write round-trip (2-state _value_as_int path)
            sig_in.value = LogicArray.from_unsigned(expected_u, width)
            await RisingEdge(dut.clk)
            await Timer(1, unit="ns")
            assert sig_out.value.to_unsigned() == expected_u

    # Signed 64-bit round-trip (LogicArray.from_signed, negative ints, to_signed)
    for sval in (0, 1, -1, 0x123456789ABCDEF, -0x123456789ABCDEF, -(1 << 63) + 1):
        dut.in_s64.value = LogicArray.from_signed(sval, 64)
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        assert dut.out_s64.value.to_signed() == -sval

    # 4-state X/Z handling (exact decode on 4-state sims, LogicArray parity everywhere)
    pat_4s = "01XZ" * 16
    la_4s = LogicArray(pat_4s)
    assert str(la_4s) == pat_4s
    assert not la_4s.is_resolvable
    if "verilator" not in cocotb.SIM_NAME.lower():
        dut.in_s64.value = la_4s
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        got_4s = dut.in_s64.value
        assert str(got_4s) == pat_4s
        assert not got_4s.is_resolvable
"""


def test_vectorval_wide_bus(tmp_path: Path) -> None:
    sim = os.getenv("SIM", "icarus").lower()
    if sim in ("ghdl", "nvc"):
        pytest.skip("SystemVerilog test")

    sv_file = tmp_path / "wide_bus_dut.sv"
    sv_file.write_text(SV_DUT)
    py_file = tmp_path / "test_wide_bus_mod.py"
    py_file.write_text(COCOTB_TEST)

    runner = get_runner(sim)
    runner.build(
        sources=[sv_file],
        hdl_toplevel="wide_bus_dut",
        build_dir=tmp_path / "sim_build",
        timescale=("1ns", "1ps"),
    )

    sys.path.insert(0, str(tmp_path))
    try:
        results_xml = runner.test(
            hdl_toplevel="wide_bus_dut",
            test_module="test_wide_bus_mod",
            build_dir=tmp_path / "sim_build",
            timescale=("1ns", "1ps"),
            extra_env={
                "PYTHONPATH": str(tmp_path)
                + os.pathsep
                + os.environ.get("PYTHONPATH", "")
            },
        )
    finally:
        if str(tmp_path) in sys.path:
            sys.path.remove(str(tmp_path))

    tree = ET.parse(results_xml)
    failures = tree.findall(".//failure")
    assert not failures, f"Simulator test failures: {[f.attrib for f in failures]}"
