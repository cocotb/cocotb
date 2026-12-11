from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from test_cocotb import (
    compile_args,
    gpi_interfaces,
    hdl_toplevel,
    hdl_toplevel_lang,
    sim_args,
    sim_build,
    sources,
    tests_dir,
)

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles
from cocotb_tools.runner import get_runner
from cocotb_tools.sim_versions import VerilatorVersion

sys.path.insert(0, str(tests_dir / "pytest"))
test_module = Path(__file__).stem
sim = os.getenv(
    "SIM",
    "icarus" if os.getenv("TOPLEVEL_LANG", "verilog") == "verilog" else "nvc",
)


@cocotb.test()
async def clock_design(dut):
    clock = Clock(dut.clk, 10, unit="us")
    cocotb.start_soon(clock.start())
    await ClockCycles(dut.clk, 10)


def run_simulation(sim, extra_build_args=None, test_args=None, wave_file=None):
    runner = get_runner(sim)
    build_args = list(compile_args)
    if extra_build_args:
        build_args = build_args + extra_build_args
    runner.build(
        always=True,
        clean=True,
        sources=sources,
        hdl_toplevel=hdl_toplevel,
        build_dir=sim_build,
        build_args=build_args,
        waves=sim not in ("xcelium",),
        wave_file=wave_file,
    )

    _test_args = list(sim_args)
    if test_args is not None:
        _test_args.extend(test_args)

    runner.test(
        hdl_toplevel_lang=hdl_toplevel_lang,
        hdl_toplevel=hdl_toplevel,
        gpi_interfaces=gpi_interfaces,
        test_module=test_module,
        test_args=_test_args,
        build_dir=sim_build,
        waves=True,
        wave_file=wave_file,
    )


@pytest.mark.simulator_required
@pytest.mark.skipif(
    sim not in ["icarus", "verilator", "xcelium", "nvc", "ghdl"],
    reason="Skipping test because it is only for Icarus, Verilator, Xcelium, NVC, and GHDL simulators",
)
def test_wave_dump():
    run_simulation(sim=sim)
    if sim == "icarus":
        dumpfile_path = sim_build / f"{hdl_toplevel}.fst"
    elif sim == "verilator":
        dumpfile_path = sim_build / "dump.vcd"
    elif sim == "xcelium":
        dumpfile_path = sim_build / "cocotb_waves.shm" / "cocotb_waves.trn"
    elif sim == "nvc":
        dumpfile_path = sim_build / f"{hdl_toplevel}.fst"
    elif sim == "ghdl":
        dumpfile_path = sim_build / f"{hdl_toplevel}.ghw"
    else:
        raise RuntimeError("Not a supported simulator")
    assert dumpfile_path.exists()


skip_saif_dump_test = True
if sim == "verilator":
    sim_version_str = subprocess.run(
        ["verilator", "--version"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    ).stdout
    sim_version = VerilatorVersion.from_commandline(sim_version_str)
    if sim_version >= VerilatorVersion("5.042"):
        skip_saif_dump_test = False


@pytest.mark.simulator_required
@pytest.mark.skipif(
    skip_saif_dump_test,
    reason="Skipping test because it is only for the Verilator simulator, v5.042 or higher",
)
def test_saif_dump():
    run_simulation(sim=sim, extra_build_args=["--trace-saif"])
    if sim == "verilator":
        dumpfile_path = sim_build / "dump.saif"
    else:
        raise RuntimeError("Not a supported simulator")
    assert dumpfile_path.exists()


@pytest.mark.simulator_required
@pytest.mark.skipif(
    sim not in ["verilator"],
    reason="Skipping test because it is only for the Verilator simulator",
)
def test_named_wave_dump():
    temp_dir = Path(tempfile.mkdtemp())
    waves_file = temp_dir / "waves.vcd"
    run_simulation(sim=sim, test_args=["--trace-file", str(waves_file)])
    if sim not in ["verilator"]:
        raise RuntimeError("Not a supported simulator")
    assert waves_file.exists()


@pytest.mark.simulator_required
@pytest.mark.skipif(
    sim not in ["icarus", "verilator"],
    reason="Skipping test because it is only for Icarus and Verilator simulators",
)
@pytest.mark.parametrize("ext", [".vcd", ".fst"])
def test_wave_file_format(tmp_path, ext):
    waves_file = tmp_path / f"custom_waves{ext}"
    run_simulation(sim=sim, wave_file=waves_file)
    assert waves_file.exists()


@pytest.mark.simulator_required
@pytest.mark.skipif(
    skip_saif_dump_test,
    reason="Skipping test because it is only for the Verilator simulator, v5.042 or higher",
)
def test_wave_file_saif(tmp_path):
    waves_file = tmp_path / "custom_waves.saif"
    run_simulation(sim=sim, wave_file=waves_file)
    assert waves_file.exists()


@pytest.mark.simulator_required
@pytest.mark.skipif(
    sim not in ["icarus", "verilator"],
    reason="Skipping test because it is only for Icarus and Verilator simulators",
)
def test_wave_file_unsupported_extension(tmp_path):
    waves_file = tmp_path / "custom_waves.invalid"
    with pytest.raises(ValueError, match="Unsupported wave file extension"):
        run_simulation(sim=sim, wave_file=waves_file)
