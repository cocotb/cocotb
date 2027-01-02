# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import cocotb
from cocotb.handle import HierarchyArrayObject, HierarchyObject


@cocotb.test()
async def test_sv_if(dut):
    """Test that signals in an interface are discovered"""

    dut.sv_if_i._discover_all()
    assert hasattr(dut.sv_if_i, "a")
    assert hasattr(dut.sv_if_i, "b")
    assert hasattr(dut.sv_if_i, "c")


@cocotb.test()
async def test_sv_intf_arr_type(dut):
    """Test that interface arrays are the correct type"""

    assert isinstance(dut.sv_if_arr, HierarchyArrayObject)


@cocotb.test()
async def test_sv_intf_arr_bounds(dut):
    for array, indices in ((dut.descending, [3, 2]), (dut.singleton, [5])):
        assert isinstance(array, HierarchyArrayObject)
        # Arrays reconstructed from individual scopes have no declared range.
        if array._handle.get_range()[2] == cocotb.simulator.RANGE_NO_DIR:
            dut._log.info("%s: no declared range reported", array._path)
        else:
            dut._log.info("%s: %s", array._path, array.range)
            assert list(array.range) == indices
        for i in indices:
            assert isinstance(array[i], HierarchyObject)
            assert array[i].a._path == f"{array._path}[{i}].a"
        assert len(array) == len(indices)
        assert list(array) == [array[i] for i in sorted(indices)]


@cocotb.test()
async def test_sv_intf_arr_len(dut):
    """Test that interface array length is correct"""
    assert len(dut.sv_if_arr) == 3


@cocotb.test()
async def test_sv_intf_arr_access(dut):
    """Test that interface array objects can be accessed"""
    for i in range(3):
        assert hasattr(dut.sv_if_arr[i], "a")
        assert hasattr(dut.sv_if_arr[i], "b")
        assert hasattr(dut.sv_if_arr[i], "c")


@cocotb.test()
async def test_sv_intf_arr_iteration(dut):
    """Test that interface arrays can be iterated"""
    count = 0
    for intf in dut.sv_if_arr:
        assert hasattr(intf, "a")
        assert hasattr(intf, "b")
        assert hasattr(intf, "c")
        count += 1

    assert count == 3
