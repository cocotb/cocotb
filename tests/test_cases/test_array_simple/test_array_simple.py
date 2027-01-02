# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
"""Test getting and setting values of arrays"""

from __future__ import annotations

import logging
import os

import pytest

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Timer
from cocotb_tools.sim_versions import GhdlVersion, VerilatorVersion

tlog = logging.getLogger("cocotb.test")
SIM_NAME = cocotb.SIM_NAME.lower()
LANGUAGE = os.environ["TOPLEVEL_LANG"].lower().strip()
ghdl_before_6_1 = SIM_NAME.startswith("ghdl") and GhdlVersion(
    cocotb.SIM_VERSION
) < GhdlVersion("6.1.0")


def _check_value(tlog, hdl, expected):
    assert hdl.value == expected
    tlog.info(f"   Found {hdl!r} ({hdl._type}) with value={hdl.value}")


@cocotb.test
@cocotb.xfail(
    ghdl_before_6_1,
    raises=Exception,
    reason="GHDL before 6.1 cannot write arrays of vectors (gh-2588)",
)
async def test_1dim_array_handles(dut):
    """Test getting and setting array values using the handle of the full array."""

    cocotb.start_soon(Clock(dut.clk, 1000, "ns").start())

    dut.array_7_downto_4.value = [0xF0, 0xE0, 0xD0, 0xC0]
    dut.array_4_to_7.value = [0xB0, 0xA0, 0x90, 0x80]
    dut.array_3_downto_0.value = [0x70, 0x60, 0x50, 0x40]
    dut.array_0_to_3.value = [0x30, 0x20, 0x10, 0x00]

    await Timer(1000, "ns")

    _check_value(tlog, dut.array_7_downto_4, [0xF0, 0xE0, 0xD0, 0xC0])
    _check_value(tlog, dut.array_4_to_7, [0xB0, 0xA0, 0x90, 0x80])
    _check_value(tlog, dut.array_3_downto_0, [0x70, 0x60, 0x50, 0x40])
    _check_value(tlog, dut.array_0_to_3, [0x30, 0x20, 0x10, 0x00])


# GHDL unable to put values on nested array types (gh-2588)
# iverilog flattens multi-dimensional unpacked arrays (gh-2595)
@cocotb.test
@cocotb.xfail(SIM_NAME.startswith(("icarus", "ghdl")), raises=Exception)
async def test_ndim_array_handles(dut):
    """Test getting and setting multi-dimensional array values using the handle of the full array."""

    cocotb.start_soon(Clock(dut.clk, 1000, "ns").start())

    dut.array_2d.value = [[0xF0, 0xE0, 0xD0, 0xC0], [0xB0, 0xA0, 0x90, 0x80]]

    await Timer(1000, "ns")

    _check_value(
        tlog, dut.array_2d, [[0xF0, 0xE0, 0xD0, 0xC0], [0xB0, 0xA0, 0x90, 0x80]]
    )


@cocotb.test
@cocotb.xfail(
    ghdl_before_6_1,
    raises=Exception,
    reason="GHDL before 6.1 cannot write arrays of vectors (gh-2588)",
)
async def test_1dim_array_indexes(dut):
    """Test getting and setting values of array indexes."""

    cocotb.start_soon(Clock(dut.clk, 1000, "ns").start())

    dut.array_7_downto_4.value = [0xF0, 0xE0, 0xD0, 0xC0]
    dut.array_4_to_7.value = [0xB0, 0xA0, 0x90, 0x80]
    dut.array_3_downto_0.value = [0x70, 0x60, 0x50, 0x40]
    dut.array_0_to_3.value = [0x30, 0x20, 0x10, 0x00]

    await Timer(1000, "ns")

    # Check indices
    _check_value(tlog, dut.array_7_downto_4[7], 0xF0)
    _check_value(tlog, dut.array_7_downto_4[4], 0xC0)
    _check_value(tlog, dut.array_4_to_7[4], 0xB0)
    _check_value(tlog, dut.array_4_to_7[7], 0x80)
    _check_value(tlog, dut.array_3_downto_0[3], 0x70)
    _check_value(tlog, dut.array_3_downto_0[0], 0x40)
    _check_value(tlog, dut.array_0_to_3[0], 0x30)
    _check_value(tlog, dut.array_0_to_3[3], 0x00)
    _check_value(tlog, dut.array_0_to_3[1], 0x20)

    # Get sub-handles through ArrayObject.__getitem__
    dut.array_7_downto_4[7].value = 0xDE
    dut.array_4_to_7[4].value = 0xFC
    dut.array_3_downto_0[0].value = 0xAB
    dut.array_0_to_3[1].value = 0x7A
    dut.array_0_to_3[3].value = 0x42

    await Timer(1000, "ns")

    _check_value(tlog, dut.array_7_downto_4[7], 0xDE)
    _check_value(tlog, dut.array_4_to_7[4], 0xFC)
    _check_value(tlog, dut.array_3_downto_0[0], 0xAB)
    _check_value(tlog, dut.array_0_to_3[1], 0x7A)
    _check_value(tlog, dut.array_0_to_3[3], 0x42)


# GHDL unable to put values on nested array types (gh-2588)
# iverilog flattens multi-dimensional unpacked arrays (gh-2595)
@cocotb.test
@cocotb.xfail(SIM_NAME.startswith(("icarus", "ghdl")), raises=Exception)
async def test_ndim_array_indexes(dut):
    """Test getting and setting values of multi-dimensional array indexes."""

    cocotb.start_soon(Clock(dut.clk, 1000, "ns").start())

    dut.array_2d.value = [[0xF0, 0xE0, 0xD0, 0xC0], [0xB0, 0xA0, 0x90, 0x80]]

    await Timer(1000, "ns")

    # Check indices
    _check_value(tlog, dut.array_2d[1], [0xB0, 0xA0, 0x90, 0x80])
    _check_value(tlog, dut.array_2d[0][31], 0xF0)
    _check_value(tlog, dut.array_2d[1][29], 0x90)
    _check_value(tlog, dut.array_2d[1][28], 0x80)

    # Get sub-handles through ArrayObject.__getitem__
    dut.array_2d[1].value = [0xDE, 0xAD, 0xBE, 0xEF]
    dut.array_2d[0][31].value = 0x0F

    await Timer(1000, "ns")

    _check_value(tlog, dut.array_2d[0][31], 0x0F)
    _check_value(tlog, dut.array_2d[0][29], 0xD0)
    _check_value(tlog, dut.array_2d[1][30], 0xAD)
    _check_value(tlog, dut.array_2d[1][28], 0xEF)


@cocotb.xfail(
    SIM_NAME.startswith("icarus"),
    reason="Icarus doesn't support structs (gh-2592)",
    raises=AttributeError,
)
@cocotb.xfail(
    ghdl_before_6_1,
    reason="GHDL unable to access record signals (gh-2591)",
    raises=AttributeError,
)
@cocotb.xfail(
    SIM_NAME.startswith("verilator")
    and VerilatorVersion(cocotb.SIM_VERSION) < VerilatorVersion("5.050"),
    reason="Verilator before 5.050 doesn't support VPI access to unpacked struct members (gh-1275)",
    raises=AttributeError,
)
@cocotb.xfail(
    SIM_NAME.startswith("riviera") and LANGUAGE == "verilog",
    reason="Riviera-PRO does not discover inout_if correctly over VPI (gh-3587, gh-3933)",
    raises=AttributeError,
)
async def test_struct_unpacked(dut):
    """Test accessing, setting, and getting unpacked struct members."""
    cocotb.start_soon(Clock(dut.clk, 1000, "ns").start())
    dut.inout_if.a_in.value = 1
    await Timer(1000, "ns")
    _check_value(tlog, dut.inout_if.a_in, 1)
    dut.inout_if.a_in.value = 0
    await Timer(1000, "ns")
    _check_value(tlog, dut.inout_if.a_in, 0)


@cocotb.test()
async def test_exceptions(dut):
    """Test that correct Exceptions are raised."""
    with pytest.raises(TypeError):
        dut.array_4_to_7.value = Exception("Exception Object")
    with pytest.raises(ValueError):
        dut.array_3_downto_0.value = [0x70, 0x60, 0x50]
    with pytest.raises(ValueError):
        dut.array_0_to_3.value = [0x40, 0x30, 0x20, 0x10, 0x00]
