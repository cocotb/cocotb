# This file is public domain, it can be freely copied without restrictions.
# SPDX-License-Identifier: CC0-1.0

TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(shell pwd)/mem_sum.sv

COCOTB_TEST_MODULES = test_mem_sum
COCOTB_TOPLEVEL = mem_sum

include $(shell cocotb-config --makefiles)/Makefile.sim
