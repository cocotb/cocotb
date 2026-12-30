# This file is public domain, it can be freely copied without restrictions.
# SPDX-License-Identifier: CC0-1.0
# Tests for mem_sum, using a memory model written in Python
from __future__ import annotations

import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, with_timeout
from cocotb_tools.runner import get_runner


class UninitializedReadError(Exception):
    """Raised when the DUT reads an address that was never written"""


class MemoryModel:
    """Memory with one read/write port, there is no HDL for it"""

    def __init__(self, dut):
        self.dut = dut
        self.data = {}  # address -> value
        self.log = []  # every access, in order

    async def run(self):
        """Handle one access per clock cycle"""
        dut = self.dut
        while True:
            await RisingEdge(dut.clk)
            if dut.rst.value or not dut.mem_en.value:
                continue
            addr = int(dut.mem_addr.value)
            if dut.mem_we.value:
                value = int(dut.mem_wdata.value)
                self.data[addr] = value
                self.log.append(("write", addr, value))
            else:
                if addr not in self.data:
                    raise UninitializedReadError(f"address {addr:#x}")
                value = self.data[addr]
                dut.mem_rdata.value = value
                self.log.append(("read", addr, value))


async def reset_dut(dut, memory):
    """Start the clock and the memory model, then reset the DUT"""
    dut.rst.value = 1
    dut.start.value = 0
    dut.base.value = 0
    dut.len.value = 0
    # Create a 10ns period clock driver on port `clk`
    Clock(dut.clk, 10, unit="ns").start()
    # Run the memory model concurrently with the test
    cocotb.start_soon(memory.run())

    await ClockCycles(dut.clk, 2)
    dut.rst.value = 0


async def run_dut(dut, base, length):
    """Start the DUT and wait for it to finish"""
    dut.base.value = base
    dut.len.value = length
    dut.start.value = 1
    await RisingEdge(dut.clk)
    dut.start.value = 0
    await with_timeout(RisingEdge(dut.done), 10, "us")
    # One more clock to get back to IDLE
    await RisingEdge(dut.clk)


@cocotb.test()
async def mem_sum_basic_test(dut):
    """Test that the sum is written after the last number"""

    memory = MemoryModel(dut)
    await reset_dut(dut, memory)

    # Run a few times without a reset in between
    for base, length in ((0x10, 8), (0x40, 3), (0x80, 1), (0xC0, 0)):
        values = [random.getrandbits(32) for _ in range(length)]
        for i, value in enumerate(values):
            memory.data[base + i] = value
        memory.log.clear()

        await run_dut(dut, base, length)

        expected = sum(values) % 2**32  # sum is 32 bits wide
        reads = [("read", base + i, v) for i, v in enumerate(values)]
        assert memory.log == [*reads, ("write", base + length, expected)]
        assert memory.data[base + length] == expected


@cocotb.test()
async def mem_sum_idle_test(dut):
    """Test that the memory is not accessed before start"""

    memory = MemoryModel(dut)
    await reset_dut(dut, memory)
    await ClockCycles(dut.clk, 10)
    assert memory.log == []


@cocotb.xfail(raises=UninitializedReadError)
@cocotb.test()
async def mem_sum_uninitialized_read_test(dut):
    """Test that the model catches a read of an unwritten address"""

    memory = MemoryModel(dut)
    memory.data[0x10] = 1  # Only write the first of 8 numbers
    await reset_dut(dut, memory)
    await run_dut(dut, base=0x10, length=8)


def test_mem_sum_runner():
    """Simulate the mem_sum example using the Python runner.

    This file can be run directly or via pytest discovery.
    """
    sim = os.getenv("SIM", "icarus")
    proj_path = Path(__file__).resolve().parent

    runner = get_runner(sim)
    runner.build(
        sources=[proj_path / "mem_sum.sv"],
        hdl_toplevel="mem_sum",
        always=True,
    )
    runner.test(hdl_toplevel="mem_sum", test_module="test_mem_sum")


if __name__ == "__main__":
    test_mem_sum_runner()
