# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

"""Test :mod:`cocotb_tools._pytest` module."""

from __future__ import annotations

import os
import shlex
from argparse import Namespace
from pathlib import Path

from pytest import (
    FixtureRequest,
    MonkeyPatch,
    Parser,
    Pytester,
    PytestPluginManager,
    fixture,
    hookimpl,
)

from cocotb_tools._pytest.runner import _find_simulator

#: List of plugin to enable
PLUGINS: tuple[str, ...] = (
    "pytester",
    "cocotb_tools._pytest.plugin",
)

TESTS_DIR: Path = Path(__file__).parent.parent.resolve()
"""Absolute path to the tests directory."""

DESIGNS_DIR: Path = TESTS_DIR / "designs"
"""Absolute path to the directory with HDL design samples."""

TEST_COCOTB_DIR: Path = TESTS_DIR / "test_cases" / "test_cocotb"
"""Absolute path to the test_cocotb directory that contains cocotb tests run for HDL design samples."""


@hookimpl(tryfirst=True)
def pytest_addoption(parser: Parser, pluginmanager: PytestPluginManager) -> None:
    """Load pytest cocotb plugin in early stage of pytest when adding options to pytest.
    This will allow to automatically load plugin when invoking ``pytest`` with ``tests/pytest_plugin`` argument
    without need of providing additional ``-p cocotb_tools.pytest.plugin`` argument.
    Most users in their projects will load plugin by defining an entry point in ``pyproject.toml`` file:

    .. code:: toml

        [project.entry-points.pytest11]
        cocotb = "cocotb_tools.pytest.plugin"

    Args:
        parser: Instance of command line arguments parser used by pytest.
        pluginmanager: Instance of pytest plugin manager.
    """
    for plugin in PLUGINS:
        if not pluginmanager.has_plugin(plugin):
            pluginmanager.import_plugin(plugin)  # import and register plugin


@fixture
def designs_dir() -> Path:
    """Absolute path to directory with HDL design samples."""
    return DESIGNS_DIR


@fixture
def test_cocotb_dir() -> Path:
    """Absolute path to directory with cocotb tests."""
    return TEST_COCOTB_DIR


@fixture(name="pytester")
def pytester_fixture(
    pytester: Pytester, request: FixtureRequest, monkeypatch: MonkeyPatch
) -> Pytester:
    """Setup :class:`pytest.Pytester` fixture."""
    option: Namespace = request.config.option

    # List of additional pytest options that will be stored in the ``pytest.ini`` file
    addopts: list[str] = [
        "--verbose",
        "--capture=no",
        "--strict-markers",
        "-p",
        "cocotb_tools._pytest.plugin",
    ]

    # Prepare content for the ``pytest.ini`` file
    pytest_ini: list[str] = [
        "[pytest]",
        "addopts = " + shlex.join(addopts),
    ]

    language: str = option.cocotb_toplevel_lang
    simulator: str = option.cocotb_simulator or _find_simulator(language=language)

    if simulator:
        pytest_ini.append(f"cocotb_simulator = {simulator}")

    if language:
        pytest_ini.append(f"cocotb_toplevel_lang = {language}")

    if option.cocotb_gpi_interfaces:
        pytest_ini.append(
            f"cocotb_gpi_interfaces = {' '.join(option.cocotb_gpi_interfaces)}"
        )

@fixture(name="pytester")
def pytester_fixture(
    pytester: Pytester, request: FixtureRequest, monkeypatch: MonkeyPatch
) -> Pytester:
    """Setup :class:`pytest.Pytester` fixture."""
    option: Namespace = request.config.option

        from cocotb_tools._pytest.runner import FixtureRunner
        from cocotb_tools._pytest.fixtures import dut

        DIR: Path = Path(__file__).parent.resolve()

        @dut(name="dut", scope="module")
        def dut_fixture(runner: FixtureRunner) -> Callable[[], object]:
            sources: list[Path] = []

            language: str = runner.option.cocotb_toplevel_lang or list(runner.instance.supported_gpi_interfaces)[0]

            if language == "verilog":
                sources += [DIR / "top.sv"]

            elif language == "vhdl":
                sources += [DIR / "top.vhd"]

            runner.build(
                hdl_toplevel="top",
                sources=sources,
            )

            return runner

        @dut(name="_", scope="module")
        def underscore_fixture(dut) -> Callable[[], object]:
            return dut
        """)

    return pytester
