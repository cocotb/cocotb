# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import find_libpython
import pytest

import cocotb
import cocotb_previews
from cocotb.triggers import Timer
from cocotb.types import Logic, LogicArray
from cocotb_tools.runner import (
    VHDL,
    Nvc,
    _as_tcl_value,
    as_sv_literal,
    as_vhdl_literal,
    get_runner,
)

pytestmark = pytest.mark.simulator_required

pytest_dir = Path(__file__).resolve().parent
tests_dir = pytest_dir.parent
sim_build = pytest_dir / "sim_build"
runner_design_dir = tests_dir / "designs" / "runner"
basic_hierarchy_module_dir = tests_dir / "designs" / "basic_hierarchy_module"
sys.path.insert(0, str(tests_dir / "pytest"))

sim = os.getenv(
    "SIM",
    "icarus" if os.getenv("TOPLEVEL_LANG", "verilog") == "verilog" else "nvc",
)

pre_cmd_sims = {
    "questa",
    "questa-qisqrun",
}


@pytest.fixture(params=[False, True])
def temp_build_dir_preview(request, monkeypatch):
    monkeypatch.setattr(
        cocotb_previews, "_enabled_features", cocotb_previews._enabled_features.copy()
    )
    if request.param:
        cocotb_previews.enable(cocotb_previews.Feature.RUNNER_TEMP_BUILD_DIR)
    else:
        cocotb_previews.disable(cocotb_previews.Feature.RUNNER_TEMP_BUILD_DIR)
    return request.param


def test_empty_string():
    assert _as_tcl_value("") == ""


def test_special_char():
    assert _as_tcl_value("Test \n end\ttest\r") == "Test\\ \\n\\ end\\\ttest\\\r"


string_define_value = '"path/to/some/(random quote)/file.wow"'


def test_sv_literal_conversion():
    assert as_vhdl_literal(123) == "123"
    assert as_vhdl_literal(67.99) == "67.99"
    assert as_sv_literal(True) == "1'b1"
    assert as_sv_literal(False) == "1'b0"
    assert as_sv_literal(Logic("1")) == "1'b1"
    assert as_sv_literal(LogicArray("01XZ")) == "4'b01XZ"
    assert as_sv_literal("test") == '"test"'
    assert as_sv_literal("'\"\\\n") == '"\'\\"\\\\\\n"'

    for invalid_logic in ("W", "L", "H", "-", "U"):
        with pytest.raises(ValueError):
            as_sv_literal(LogicArray(invalid_logic))
        with pytest.raises(ValueError):
            as_sv_literal(Logic(invalid_logic))

    with pytest.raises(TypeError):
        as_sv_literal(object())
    with pytest.raises(TypeError):
        as_sv_literal(None)
    with pytest.raises(TypeError):
        as_sv_literal([])


def test_vhdl_literal_conversion():
    assert as_vhdl_literal(123) == "123"
    assert as_vhdl_literal(67.99) == "67.99"
    assert as_vhdl_literal(True) == "true"
    assert as_vhdl_literal(False) == "false"
    assert as_vhdl_literal(Logic("1")) == "1"
    assert as_vhdl_literal(LogicArray("UX01ZWHL-")) == "UX01ZWHL-"
    assert as_vhdl_literal("test") == '"test"'
    assert as_vhdl_literal("'\"\\") == '"\'""\\"'

    with pytest.raises(TypeError):
        as_vhdl_literal(object())
    with pytest.raises(TypeError):
        as_vhdl_literal(None)
    with pytest.raises(TypeError):
        as_vhdl_literal([])


@cocotb.test()
async def cocotb_runner_test(dut):
    await Timer(1, "ns")

    WIDTH_IN = int(os.environ.get("WIDTH_IN", "8"))
    WIDTH_OUT = int(os.environ.get("WIDTH_OUT", "8"))

    assert len(dut.data_in) == WIDTH_IN
    assert len(dut.data_out) == WIDTH_OUT


@pytest.mark.parametrize(
    "parameters", [{"WIDTH_IN": "8", "WIDTH_OUT": "16"}, {"WIDTH_IN": "16"}]
)
@pytest.mark.parametrize("clean_build", [False, True])
@pytest.mark.parametrize("pre_cmd", [["touch pre_cmd_test_file;"], None])
@pytest.mark.parametrize("static_build_dir", [False, True])
def test_runner(
    parameters,
    pre_cmd,
    clean_build,
    static_build_dir,
    temp_build_dir_preview,
    monkeypatch,
    tmp_path,
):
    if sim not in pre_cmd_sims and pre_cmd is not None:
        pytest.skip("This simulator does not support pre_cmd")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    hdl_toplevel_lang = os.getenv("TOPLEVEL_LANG", "verilog")
    vhdl_gpi_interfaces = os.getenv("VHDL_GPI_INTERFACE", None)

    if hdl_toplevel_lang == "verilog":
        sources = [runner_design_dir / "runner.sv"]
        gpi_interfaces = ["vpi"]
    else:
        sources = [runner_design_dir / "runner.vhdl"]
        gpi_interfaces = [vhdl_gpi_interfaces]

    runner = get_runner(sim)
    compile_args = [VHDL("-v93")] if sim == "xcelium" else []

    build_dir = None
    if static_build_dir:
        # Pre-make build directory and test file for clean build assertions
        build_dir_name = (
            "_".join(f"{key}={value}" for key, value in parameters.items())
            + ("_pre_cmd" if pre_cmd is not None else "")
            + ("_clean" if clean_build else "")
        )
        build_dir = sim_build / "test_runner" / build_dir_name
        build_dir.mkdir(parents=True, exist_ok=True)
        (build_dir / "clean_test_file").touch()

    runner.build(
        sources=sources,
        hdl_toplevel="runner",
        parameters=parameters,
        defines={"DEFINE": 4, "DEFINE_STR": string_define_value},
        includes=[basic_hierarchy_module_dir],
        build_args=compile_args,
        clean=clean_build,
        build_dir=build_dir,
    )

    if static_build_dir:
        assert runner.build_dir == build_dir
    elif temp_build_dir_preview:
        assert runner.build_dir.parent == tmp_path
        assert runner.build_dir.name.startswith("sim_build_")
    else:
        assert runner.build_dir == tmp_path / "sim_build"

    runner.test(
        hdl_toplevel="runner",
        test_module="test_runner",
        pre_cmd=pre_cmd,
        gpi_interfaces=gpi_interfaces,
        extra_env=parameters,
    )

    # Assert pre_cmd result. Questa flows only, at the moment
    if sim in pre_cmd_sims:
        if pre_cmd is not None:
            assert (runner.build_dir / "pre_cmd_test_file").is_file()
        else:
            assert not (runner.build_dir / "pre_cmd_test_file").is_file()

    # In case clean_build runner.build() must purge test directory completely,
    # with the test file inside
    if clean_build and static_build_dir:
        assert not (runner.build_dir / "clean_test_file").is_file()
    elif static_build_dir:
        assert (runner.build_dir / "clean_test_file").is_file()


@pytest.mark.skipif(
    sim in ("questa", "questa-qisqrun", "riviera", "activehdl"),
    reason="This simulator must run in the build directory (gh-5097)",
)
def test_runner_test_dir(tmp_path):
    hdl_toplevel_lang = os.getenv("TOPLEVEL_LANG", "verilog")

    if hdl_toplevel_lang == "verilog":
        sources = [runner_design_dir / "runner.sv"]
        gpi_interfaces = ["vpi"]
    else:
        sources = [runner_design_dir / "runner.vhdl"]
        gpi_interfaces = [os.getenv("VHDL_GPI_INTERFACE", None)]

    build_dir = tmp_path / "build"
    test_dir = tmp_path / "test"
    parameters = {"WIDTH_IN": "8", "WIDTH_OUT": "16"}

    runner = get_runner(sim)
    runner.build(
        sources=sources,
        hdl_toplevel="runner",
        parameters=parameters,
        defines={"DEFINE": 4, "DEFINE_STR": string_define_value},
        includes=[basic_hierarchy_module_dir],
        build_args=[VHDL("-v93")] if sim == "xcelium" else [],
        build_dir=build_dir,
    )

    results_xml = runner.test(
        hdl_toplevel="runner",
        test_module="test_runner",
        gpi_interfaces=gpi_interfaces,
        extra_env=parameters,
        build_dir=build_dir,
        test_dir=test_dir,
    )

    assert results_xml.parent == test_dir
    assert results_xml.is_file()


@pytest.mark.skipif(
    sim != "ghdl", reason="Skipping test because it is only for the GHDL simulator"
)
def test_ghdl_build_cwd(tmp_path):
    build_dir = tmp_path / "build"
    test_dir = tmp_path / "test"
    test_dir.mkdir()
    parameters = {"WIDTH_IN": "8", "WIDTH_OUT": "16"}

    runner = get_runner(sim)
    runner.build(
        sources=[runner_design_dir / "runner.vhdl"],
        hdl_toplevel="runner",
        parameters=parameters,
        build_dir=build_dir,
        cwd=test_dir,
    )

    results_xml = runner.test(
        hdl_toplevel="runner",
        test_module="test_runner",
        extra_env=parameters,
        build_dir=build_dir,
        test_dir=test_dir,
    )

    assert results_xml.is_file()


@pytest.mark.skipif(
    sim != "nvc", reason="Skipping test because it is only for the NVC simulator"
)
def test_nvc_verilog_build(tmp_path):
    # cocotb can't test a Verilog toplevel on NVC, so only analysis is checked.
    get_runner(sim).build(
        sources=[runner_design_dir / "runner.sv"],
        defines={"DEFINE": 4, "DEFINE_STR": string_define_value},
        includes=[basic_hierarchy_module_dir],
        build_dir=tmp_path,
    )


@pytest.mark.skipif(
    sim != "nvc", reason="Skipping test because it is only for the NVC simulator"
)
def test_nvc_analysis_args(tmp_path):
    source = tmp_path / "shared_variable.vhd"
    # A shared variable with a non-protected type requires relaxed analysis.
    source.write_text(
        """\
entity shared_variable is
end entity;

architecture rtl of shared_variable is
    shared variable counter : integer := 0;
begin
end architecture;
""",
        encoding="utf-8",
    )

    runner = Nvc()
    runner.build(
        sources=[source],
        build_args=["--std=2008"],
        analysis_args=["--relaxed"],
        build_dir=tmp_path / "relaxed",
    )
    with pytest.raises(RuntimeError, match="Command failed with return code"):
        runner.build(
            sources=[source],
            build_args=["--std=2008"],
            build_dir=tmp_path / "strict",
        )


def test_missing_libpython(monkeypatch):
    hdl_toplevel_lang = os.getenv("TOPLEVEL_LANG", "verilog")
    if hdl_toplevel_lang == "verilog":
        hdl_sources = [runner_design_dir / "runner.sv"]
        gpi_interfaces = ["vpi"]
    else:
        hdl_sources = [runner_design_dir / "runner.vhdl"]
        gpi_interfaces = [os.getenv("VHDL_GPI_INTERFACE", None)]

    sim_tool = os.getenv(
        "SIM",
        "icarus" if os.getenv("TOPLEVEL_LANG", "verilog") == "verilog" else "nvc",
    )
    sim_runner = get_runner(sim_tool)
    sim_params = {
        "WIDTH_IN": "8",
        "WIDTH_OUT": "8",
    }
    build_args = [VHDL("-v93")] if sim_tool == "xcelium" else []
    build_dir = sim_build / "test_missing_libpython"

    build_dir.mkdir(parents=True, exist_ok=True)

    sim_runner.build(
        sources=hdl_sources,
        hdl_toplevel="runner",
        parameters=sim_params,
        defines={"DEFINE": 4, "DEFINE_STR": string_define_value},
        includes=[basic_hierarchy_module_dir],
        build_args=build_args,
        build_dir=build_dir,
    )

    def mock_find_libpython():
        return None

    monkeypatch.setattr(find_libpython, "find_libpython", mock_find_libpython)

    with pytest.raises(ValueError):
        sim_runner.test(
            hdl_toplevel="runner",
            test_module="test_runner",
            gpi_interfaces=gpi_interfaces,
            extra_env=sim_params,
        )
