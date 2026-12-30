# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

"""Collector to collect cocotb tests from HDL simulation with cocotb pytest plugin.

Cocotb tests can be collected only by pytest running inside HDL simulator, because only there
the ``cocotb.top`` handle and the real design are available. The flow is:

1. The main pytest parent process (``--collect-only``) replaces each cocotb runner
   (implicit test function that runs HDL simulation) with the :class:`CocotbRunner` collector.
2. :class:`CocotbRunner` runs the cocotb runner (fixtures setup, HDL build, HDL simulation, fixtures teardown)
   with the ``COCOTB_PYTEST_COLLECT_ONLY`` environment variable set.
3. Pytest sub-process (:class:`cocotb_tools._pytest._regression.RegressionManager`) collects only cocotb tests
   and stores collect reports in the file provided by the ``COCOTB_PYTEST_COLLECT_REPORT_FILE``
   environment variable. It does not run them. The file is in NDJSON (Newline Delimited JSON) format,
   one report per line, one line per collected Python module.
4. :class:`CocotbRunner` loads all reports from that file and creates one :class:`CocotbTest`
   for each collected cocotb test.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pytest import (
    CallInfo,
    Collector,
    CollectReport,
    Item,
)

#: Environment variable that switches pytest sub-process (HDL simulator) to collect only mode.
COLLECT_ONLY_ENV: str = "COCOTB_PYTEST_COLLECT_ONLY"

#: Environment variable with path to NDJSON file where pytest sub-process stores collect reports.
COLLECT_REPORT_FILE_ENV: str = "COCOTB_PYTEST_COLLECT_REPORT_FILE"


class CocotbTest(Item):
    """Collected cocotb test that was reported by pytest sub-process (HDL simulator).

    It is only a representation of cocotb test used by the main pytest parent process.
    Cocotb tests are executed by cocotb runners.
    """

    def runtest(self) -> None:
        """Run test.

        Raises:
            RuntimeError: Always, cocotb test can be run only by its cocotb runner.
        """
        raise RuntimeError(
            f"Cocotb test {self.nodeid!r} can be only run by its cocotb runner"
        )


class CocotbRunner(Collector):
    """Collector to collect cocotb tests from HDL simulation with cocotb pytest plugin.

    Running HDL simulation to only collect cocotb tests can be costly (build of HDL design, starting simulator).
    Use the ``--cocotb-collect-without-runner`` option to collect cocotb tests statically.
    """

    def __init__(self, *args: Any, item: Item, **kwargs: Any) -> None:
        """Create a new instance of collector that will collect cocotb tests from HDL simulator.

        Args:
            args: Positional arguments passed to the :class:`pytest.Collector` class.
            item: Cocotb runner (implicit test function) that will run HDL simulation.
            kwargs: Keyword arguments passed to the :class:`pytest.Collector` class.
        """
        super().__init__(*args, **kwargs)

        self.item: Item = item
        """Instance of collected cocotb runner that will run HDL simulation with cocotb tests."""

    def collect(self) -> Iterable[Item | Collector]:
        """Collect cocotb tests from HDL simulation.

        Returns:
            Representation of cocotb tests that were collected by pytest sub-process (HDL simulator).

        Raises:
            Collector.CollectError: Collecting of cocotb tests failed in HDL simulator
                or HDL simulator terminated without producing a report.
            Exception: Any exception raised by the cocotb runner, for example from a failed DUT fixture.
                Skipped cocotb runner is reported by pytest as skipped collector.
        """
        items: list[Item | Collector] = []
        reports: list[CollectReport] = []

        # Environment variables are inherited by pytest sub-process when running HDL simulation.
        # Reports are appended to a single NDJSON file, one line per collected Python module.
        # The file is created by pytest sub-process inside a temporary directory instead of using an open
        # temporary file, because other process cannot reopen still open temporary file on some platforms (Windows).
        with TemporaryDirectory() as directory:
            report_file: Path = Path(directory) / "collect_report.ndjson"

            os.environ[COLLECT_REPORT_FILE_ENV] = str(report_file)
            os.environ[COLLECT_ONLY_ENV] = "1"

            try:
                call: CallInfo[None] = CallInfo.from_call(self._call, when="collect")
            finally:
                # Do not leak collect-only mode to cocotb runners executed later by the main pytest process
                del os.environ[COLLECT_REPORT_FILE_ENV]
                del os.environ[COLLECT_ONLY_ENV]

            if call.excinfo is not None:
                # Cocotb runner is calling sys.exit() when HDL simulator failed and did not produce results,
                # for example when Python module with cocotb tests cannot be imported by HDL simulator.
                # Do not let it terminate the main pytest process, report it as collection error.
                if isinstance(call.excinfo.value, SystemExit):
                    raise Collector.CollectError(
                        f"Collecting cocotb tests from HDL simulation failed with exit code {call.excinfo.value.code!r}. "
                        "Check output from HDL simulator."
                    )

                raise call.excinfo.value

            reports = self._read_reports(report_file)

        failed: list[str] = [
            str(report.longrepr) for report in reports if report.failed
        ]

        if failed:
            raise Collector.CollectError("\n".join(failed))

        for report in reports:
            # Node identifiers are already mangled by pytest sub-process (cocotb runner + cocotb test)
            for nodeid in getattr(report, "nodeids", ()):
                item = CocotbTest.from_parent(
                    parent=self,
                    name=nodeid.rpartition("::")[2],
                    nodeid=nodeid,
                )

                item.add_marker("cocotb")
                items.append(item)

        return items

    def _read_reports(self, path: Path) -> list[CollectReport]:
        """Read all collect reports created by pytest sub-process (HDL simulator).

        Args:
            path: Path to NDJSON file with collect reports, one line per collected Python module.

        Returns:
            Collect reports in the same order as they were created. The list is empty when
            HDL simulator did not collect any Python module (the file does not exist).
        """
        config = self.config
        reports: list[CollectReport] = []

        if not path.is_file():
            return reports

        with path.open() as fp:
            for line in fp:
                if not line.strip():
                    continue

                report = config.hook.pytest_report_from_serializable(
                    config=config, data=json.loads(line)
                )

                if isinstance(report, CollectReport):
                    reports.append(report)

        return reports

    def _call(self) -> None:
        """Call item with setup and teardown.

        This is a minimal version of the pytest runtest protocol without creating test reports.
        Teardown is always called to release resources created by fixtures, even if setup or call failed.
        """
        item = self.item
        ihook = item.ihook

        try:
            ihook.pytest_runtest_setup(item=item)
            ihook.pytest_runtest_call(item=item)
        finally:
            ihook.pytest_runtest_teardown(item=item, nextitem=None)
