# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

"""Tests focused on running cocotb tests with the pytest-xdist plugin.

Pytest-xdist schedules whole test items. The cocotb runner (implicit test function that runs HDL simulation) is
replicated once per worker and each replica runs only its own shard of cocotb tests.
"""

from __future__ import annotations

from textwrap import dedent

import pytest
from pytest import Pytester, RunResult

from cocotb_tools._pytest._controller import _add_shard_to_name

pytest.importorskip("xdist")


def _make_module(pytester: Pytester, name: str, tests: int, fail: int = -1) -> None:
    """Create Python module with cocotb tests that record on which xdist worker they were run.

    Args:
        pytester: Pytester fixture.
        name: Name of Python module.
        tests: Number of cocotb tests (``test_0``, ``test_1``, ...).
        fail: Index of cocotb test that must fail. By default none.
    """
    body: str = "\n".join(
        dedent(f"""
        @pytest.mark.cocotb
        async def test_{i}(dut) -> None:
            record("test_{i}")
            {"assert False" if i == fail else "pass"}
        """)
        for i in range(tests)
    )

    header: str = dedent(f"""
        import os
        from pathlib import Path

        import pytest

        def record(test):
            with Path(__file__).with_name("{name}.log").open("a") as fp:
                fp.write(f"{{test}} {{os.environ.get('PYTEST_XDIST_WORKER')}}\\n")
        """)

    pytester.makepyfile(**{name: header + body})


def _records(pytester: Pytester, name: str) -> list[tuple[str, str]]:
    """Get (test, worker) pairs recorded by cocotb tests."""
    lines = (pytester.path / f"{name}.log").read_text().splitlines()
    return [(line.split()[0], line.split()[1]) for line in lines]


def test_pytest_plugin_xdist_shard_name() -> None:
    """Test names of replicated cocotb runners."""
    assert _add_shard_to_name("dut", 0) == "dut[shard0]"
    assert _add_shard_to_name("dut[a-b]", 3) == "dut[a-b-shard3]"


@pytest.mark.simulator_required
def test_pytest_plugin_xdist_distribute_tests(pytester: Pytester) -> None:
    """Test that cocotb tests from the same cocotb runner are distributed between workers."""
    _make_module(pytester, "test_dist", 4)

    result: RunResult = pytester.runpytest_subprocess("-n", "2")
    assert not result.ret
    result.assert_outcomes(passed=4)

    records = _records(pytester, "test_dist")

    # Each cocotb test was run exactly once
    assert sorted(test for test, _ in records) == [f"test_{i}" for i in range(4)]

    # Both workers got some of cocotb tests
    assert {worker for _, worker in records} == {"gw0", "gw1"}

    # Each worker has own build directory, they cannot overwrite artifacts of each other
    assert (pytester.path / "sim_build" / "test_dist" / "gw0").is_dir()
    assert (pytester.path / "sim_build" / "test_dist" / "gw1").is_dir()


@pytest.mark.simulator_required
def test_pytest_plugin_xdist_stable_test_identifiers(pytester: Pytester) -> None:
    """Test that identifiers of cocotb tests do not depend on number of workers and shards."""
    _make_module(pytester, "test_ids", 2)

    result: RunResult = pytester.runpytest_subprocess("-n", "2", "-v")
    assert not result.ret
    result.stdout.fnmatch_lines(["*test_ids.py::dut::test_ids.test_0 PASSED*"])
    result.stdout.no_fnmatch_line("*::dut[[]shard*]::*")


@pytest.mark.simulator_required
def test_pytest_plugin_xdist_one_worker_no_replicas(pytester: Pytester) -> None:
    """Test that cocotb runner is not replicated with a single worker."""
    _make_module(pytester, "test_one", 3)

    result: RunResult = pytester.runpytest_subprocess("-n", "1", "-v")
    assert not result.ret
    result.assert_outcomes(passed=3)
    result.stdout.no_fnmatch_line("*shard*")

    assert {worker for _, worker in _records(pytester, "test_one")} == {"gw0"}


@pytest.mark.simulator_required
def test_pytest_plugin_xdist_more_workers_than_tests(pytester: Pytester) -> None:
    """Test that shards without any cocotb test do not fail."""
    _make_module(pytester, "test_few", 2)

    result: RunResult = pytester.runpytest_subprocess("-n", "4")
    assert not result.ret
    result.assert_outcomes(passed=2)

    assert sorted(test for test, _ in _records(pytester, "test_few")) == [
        "test_0",
        "test_1",
    ]


@pytest.mark.simulator_required
def test_pytest_plugin_xdist_failed_test(pytester: Pytester) -> None:
    """Test that failed cocotb test in one shard is reported and does not stop other shards."""
    _make_module(pytester, "test_fail", 4, fail=1)

    result: RunResult = pytester.runpytest_subprocess("-n", "2")
    assert result.ret
    result.assert_outcomes(passed=3, failed=1)
    assert len(_records(pytester, "test_fail")) == 4


@pytest.mark.simulator_required
def test_pytest_plugin_xdist_collect_only(pytester: Pytester) -> None:
    """Test that collecting only with workers lists each cocotb test once, without shards."""
    _make_module(pytester, "test_co", 3)

    result: RunResult = pytester.runpytest_subprocess("-n", "2", "--collect-only")
    assert not result.ret
    result.stdout.fnmatch_lines(
        ["*test_co.test_0*", "*test_co.test_2*", "*3 tests collected*"]
    )
    result.stdout.no_fnmatch_line("*shard*")
