# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

from __future__ import annotations

from pathlib import Path

from cocotb_tools.combine_results import combine_results


def test_combine_results_counts_testcases(tmp_path: Path) -> None:
    (tmp_path / "results-first.xml").write_text(
        '<testsuites><testsuite name="shared" tests="2" failures="0">'
        '<testcase name="failed"><failure /></testcase>'
        '<testcase name="passed" /></testsuite></testsuites>'
    )
    (tmp_path / "results-second.xml").write_text(
        '<testsuites><testsuite name="shared">'
        '<testcase name="errored"><error /></testcase>'
        '<testcase name="skipped"><skipped /></testcase></testsuite>'
        '<testsuite name="standalone"><testcase name="other" /></testsuite></testsuites>'
    )
    results = combine_results([tmp_path])
    assert results.testsuite_count == 2
    assert results.testcase_count == 5
    assert {case.get("name") for _, case in results.failed_testcases} == {
        "errored",
        "failed",
    }

    suites = {suite.get("name"): suite for suite in results.testsuites}
    assert suites["standalone"].get("tests") is None
    suite = suites["shared"]
    assert suite.get("tests") == "4"
    assert suite.get("failures") == "1"
    assert suite.get("errors") == "1"
    assert suite.get("skipped") == "1"
    assert {case.get("name") for case in suite} == {
        "errored",
        "failed",
        "passed",
        "skipped",
    }
