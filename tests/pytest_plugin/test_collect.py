# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

"""Tests focused on collecting cocotb tests."""

from __future__ import annotations

import os
from textwrap import dedent

import pytest
from pytest import ExitCode, Pytester, RunResult


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_simple(pytester: Pytester) -> None:
    """Test ``pytest --collect-only``."""
    pytester.makepyfile(
        test_pytest_plugin='''
        """Cocotb tests with pytest."""
        from __future__ import annotations

        import pytest

        @pytest.mark.cocotb
        async def test_1(dut) -> None:
            pass

        @pytest.mark.cocotb
        async def test_2(dut) -> None:
            pass
        '''
    )

    result: RunResult = pytester.runpytest("--collect-only")
    assert not result.ret
    assert result.parseoutcomes()["tests"] == 2
    result.stdout.fnmatch_lines(["*test_1*", "*test_2*"])


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_does_not_run_tests(pytester: Pytester) -> None:
    """Test that ``pytest --collect-only`` is not running collected cocotb tests."""
    pytester.makepyfile(
        test_pytest_plugin='''
        """Cocotb tests with pytest."""
        from __future__ import annotations

        import pytest

        @pytest.mark.cocotb
        async def test_fail(dut) -> None:
            assert False
        '''
    )

    result: RunResult = pytester.runpytest("--collect-only")
    assert not result.ret
    assert result.parseoutcomes()["test"] == 1


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_multiple_modules(pytester: Pytester) -> None:
    """Test ``pytest --collect-only`` with cocotb tests from many Python modules."""
    for name, tests in (("test_a", 2), ("test_b", 3)):
        body: str = "\n".join(
            dedent(f"""
            @pytest.mark.cocotb
            async def test_{i}(dut) -> None:
                pass
            """)
            for i in range(tests)
        )

        pytester.makepyfile(**{name: f"import pytest\n\n{body}"})

    result: RunResult = pytester.runpytest("--collect-only")
    assert not result.ret
    assert result.parseoutcomes()["tests"] == 5
    result.stdout.fnmatch_lines(["*test_a.test_0*", "*test_b.test_2*"])


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_error(pytester: Pytester) -> None:
    """Test ``pytest --collect-only`` when cocotb test module cannot be imported by simulator."""
    pytester.makepyfile(
        test_pytest_plugin="""
        import pytest

        @pytest.mark.cocotb
        async def test_1(dut) -> None:
            pass

        @pytest.mark.cocotb
        async def test_2(dut) -> None:
            pass
        """
    )

    pytester.makeconftest(
        pytester.path.joinpath("conftest.py").read_text()
        + dedent("""
        @dut(name="broken", scope="module")
        def broken(runner):
            raise RuntimeError("build failed")
        """)
    )

    pytester.makepyfile(
        test_broken="""
        import pytest

        @pytest.mark.cocotb
        async def test_1(broken) -> None:
            pass
        """
    )

    result: RunResult = pytester.runpytest(
        "--collect-only", "--continue-on-collection-errors"
    )
    assert result.ret
    result.stdout.fnmatch_lines(["*test_pytest_plugin.test_1*", "*build failed*"])


def _make_module(pytester: Pytester, name: str, tests: int) -> None:
    """Create Python module with cocotb tests named ``test_0``, ``test_1``, ..."""
    body: str = "\n".join(
        dedent(f"""
        @pytest.mark.cocotb
        async def test_{i}(dut) -> None:
            pass
        """)
        for i in range(tests)
    )

    pytester.makepyfile(**{name: f"import pytest\n\n{body}"})


def test_pytest_plugin_collect_without_runner(pytester: Pytester) -> None:
    """Test ``--cocotb-collect-without-runner`` collects statically, without running HDL simulation."""
    _make_module(pytester, "test_static", 3)

    result: RunResult = pytester.runpytest(
        "--collect-only", "--cocotb-collect-without-runner"
    )
    assert not result.ret
    assert result.parseoutcomes()["tests"] == 3
    assert not (pytester.path / "sim_build").exists()


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_keyword(pytester: Pytester) -> None:
    """Test that collected cocotb tests can be selected with the ``-k`` option."""
    _make_module(pytester, "test_select", 3)

    result: RunResult = pytester.runpytest("--collect-only", "-k", "test_2")
    assert not result.ret
    result.stdout.fnmatch_lines(
        ["*test_select.test_2*", "*1/3 tests collected (2 deselected)*"]
    )


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_marker(pytester: Pytester) -> None:
    """Test that collected cocotb tests are marked with ``cocotb`` and can be selected with ``-m``."""
    _make_module(pytester, "test_marker", 2)

    result: RunResult = pytester.runpytest("--collect-only", "-m", "cocotb")
    assert not result.ret
    assert result.parseoutcomes()["tests"] == 2


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_many_modules_one_runner(
    pytester: Pytester,
) -> None:
    """Test that cocotb tests from all Python modules are collected by a single cocotb runner."""
    _make_module(pytester, "test_a", 2)
    _make_module(pytester, "test_b", 3)

    pytester.makeconftest(
        pytester.path.joinpath("conftest.py").read_text()
        + dedent("""
        @dut(name="shared", scope="session")
        def shared(request):
            runner = FixtureRunner(request)
            language = runner.option.cocotb_toplevel_lang or list(runner.instance.supported_gpi_interfaces)[0]
            runner.build(hdl_toplevel="top", sources=[DIR / ("top.vhd" if language == "vhdl" else "top.sv")])
            runner.test_modules = ["test_a", "test_b"]
            return runner
        """)
    )

    pytester.makepyfile(
        test_shared="""
        import pytest

        @pytest.mark.cocotb
        async def test_shared(shared) -> None:
            pass
        """
    )

    result: RunResult = pytester.runpytest("--collect-only", "test_shared.py")
    assert not result.ret

    # Module test_a and test_b are reported by the same HDL simulation, none of them can be lost.
    # The shared runner also collects the test_shared module that is loaded by default.
    tests: int = result.parseoutcomes()["tests"]
    assert tests >= 5
    result.stdout.fnmatch_lines(["*test_a.test_1*", "*test_b.test_2*"])


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_skipped_runner(pytester: Pytester) -> None:
    """Test that skipped cocotb runner is not reported as collection error."""
    pytester.makeconftest(
        pytester.path.joinpath("conftest.py").read_text()
        + dedent("""
        @dut(name="skipped", scope="module")
        def skipped(runner):
            pytest.skip("not available")
        """).replace("@dut", "import pytest\n\n@dut", 1)
    )

    pytester.makepyfile(
        test_skipped="""
        import pytest

        @pytest.mark.cocotb
        async def test_1(skipped) -> None:
            pass
        """
    )

    result: RunResult = pytester.runpytest("--collect-only")
    assert result.ret == ExitCode.NO_TESTS_COLLECTED
    assert "error" not in result.parseoutcomes()


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_error_in_simulator(pytester: Pytester) -> None:
    """Test that error raised only inside HDL simulator is reported as collection error."""
    pytester.makepyfile(
        test_sim_error="""
        import cocotb
        import pytest

        # Module is imported correctly by the main pytest process, but not by HDL simulator
        if getattr(cocotb, "is_simulation", False):
            raise RuntimeError("only simulator fails")

        @pytest.mark.cocotb
        async def test_1(dut) -> None:
            pass
        """
    )

    result: RunResult = pytester.runpytest("--collect-only")
    assert result.ret
    result.stdout.fnmatch_lines(
        ["*Collecting cocotb tests from HDL simulation failed*"]
    )


@pytest.mark.simulator_required
def test_pytest_plugin_collect_only_environment_is_restored(
    pytester: Pytester,
) -> None:
    """Test that collect-only environment variables do not leak to the main pytest process."""
    _make_module(pytester, "test_env", 1)

    result: RunResult = pytester.runpytest("--collect-only")
    assert not result.ret
    assert "COCOTB_PYTEST_COLLECT_ONLY" not in os.environ
    assert "COCOTB_PYTEST_COLLECT_REPORT_FILE" not in os.environ


@pytest.mark.simulator_required
def test_pytest_plugin_async_fixture_from_first_test(pytester: Pytester) -> None:
    """Test that fixtures requested by the first cocotb test do not leak into the cocotb runner.

    The cocotb runner is shared by all cocotb tests. Asynchronous fixtures can be set up only by the simulator.
    """
    pytester.makepyfile(
        test_first="""
        import pytest

        @pytest.fixture
        async def setup(dut):
            pass

        @pytest.mark.cocotb
        async def test_1(dut, setup) -> None:
            pass

        @pytest.mark.cocotb
        async def test_2(dut) -> None:
            pass
        """
    )

    result: RunResult = pytester.runpytest()
    assert not result.ret
    result.assert_outcomes(passed=2)
