# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from cocotb import simtime


def test_convert_non_step_units_ignore_time_precision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simtime, "time_precision", -9)

    assert simtime.convert(500, "ps", to="ns") == 0.5
    assert simtime.convert(500, "ps", to="ns", round_mode="floor") == 0.5
    assert simtime.convert(Decimal("500"), "ps", to="ns") == 0.5
    assert simtime.convert(Fraction(1, 2), "ns", to="ps") == 500.0

    monkeypatch.setattr(simtime, "time_precision", -15)
    assert simtime.convert(0.5, "fs", to="ps") == 0.0005


def test_convert_step_to_step_quantizes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(simtime, "time_precision", -15)

    assert simtime.convert(5, "step", to="step") == 5
    with pytest.raises(ValueError):
        simtime.convert(1.5, "step", to="step")
    assert simtime.convert(1.5, "step", to="step", round_mode="floor") == 1
    assert simtime.convert(1.5, "step", to="step", round_mode="ceil") == 2
    assert simtime.convert(1.5, "step", to="step", round_mode="round") == 2


def test_convert_step_to_unit_and_unit_to_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(simtime, "time_precision", -12)

    assert simtime.convert(500, "step", to="ns") == 0.5
    assert simtime.convert(0.5, "ns", to="step") == 500
    assert isinstance(simtime.convert(0.5, "ns", to="step"), int)
