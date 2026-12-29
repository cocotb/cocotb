# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def drive_reserved_word_port(dut):
    # "class" is also a Python keyword, so dut.class is a syntax error.
    port = dut["class"]
    for value in (1, 0, 1):
        port.value = value
        await Timer(1, "ns")
        assert port.value == value
        assert dut.out.value == value
