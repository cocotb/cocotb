# Copyright cocotb contributors
# Copyright (c) 2013 Potential Ventures Ltd
# Copyright (c) 2013 SolarFlare Communications Inc
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

"""Tools for dealing with simulated time."""

from __future__ import annotations

import os
import sys
import warnings
from decimal import Decimal
from fractions import Fraction
from functools import cache
from math import ceil, floor
from typing import Literal, cast, overload

import cocotb.simulator

if sys.version_info >= (3, 10):
    from typing import TypeAlias

__all__ = (
    "RoundMode",
    "TimeUnit",
    "convert",
    "get_sim_time",
    "report_precision",
    "time_precision",
)

RoundMode: TypeAlias = Literal["error", "round", "ceil", "floor"]
"""
How to handle non-integral step values when quantizing to simulator time steps.

One of ``'error'``, ``'round'``, ``'ceil'``, or ``'floor'``.

When *round_mode* is ``"error"``, a :exc:`ValueError` is thrown if the value cannot
be accurately represented in terms of simulator time steps.
When *round_mode* is ``"round"``, ``"ceil"``, or ``"floor"``, the corresponding
rounding function from the standard library will be used to round to a simulator
time step.
"""

TimeUnit: TypeAlias = Literal["step", "fs", "ps", "ns", "us", "ms", "sec"]
"""Unit of simulated time.

One of ``'step'``, ``'fs'``, ``'ps'``, ``'ns'``, ``'us'``, ``'ms'``, or ``'sec'``.

``'step'`` represents a quanta of simulated time,
as defined by the precision specified in ``timescale`` pragmas in Verilog source code,
or by :make:var:`COCOTB_HDL_TIMEPRECISION`.
"""


@overload
def convert(
    value: float | Fraction | Decimal,
    unit: TimeUnit,
    *,
    to: Literal["step"],
    round_mode: RoundMode | None = None,
) -> int: ...


@overload
def convert(
    value: float | Fraction | Decimal,
    unit: TimeUnit,
    *,
    to: Literal["fs", "ps", "ns", "us", "ms", "sec"],
    round_mode: RoundMode | None = None,
) -> float: ...


def convert(
    value: float | Decimal | Fraction,
    unit: TimeUnit,
    *,
    to: TimeUnit,
    round_mode: RoundMode | None = None,
) -> float:
    """Convert time values from one unit to another unit.

    Args:
        value: The time value.

        unit: The unit of *value* (one of ``'step'``, ``'fs'``, ``'ps'``, ``'ns'``, ``'us'``, ``'ms'``, ``'sec'``).

        to: The unit to convert *value* to (one of ``'step'``, ``'fs'``, ``'ps'``, ``'ns'``, ``'us'``, ``'ms'``, ``'sec'``).

        round_mode:
            How to handle non-integral step values (one of ``'error'``, ``'round'``, ``'ceil'``, ``'floor'``).

            .. note::
                This only applies when converting to ``'step'`` units.
                For other units, standard floating-point arithmetic is used.

            When *round_mode* is ``"error"``, a :exc:`ValueError` is thrown if the value cannot
            be accurately represented in terms of simulator time steps.
            When *round_mode* is ``"round"``, ``"ceil"``, or ``"floor"``, the corresponding
            rounding function from the standard library will be used to round to a simulator
            time step.
            When *round_mode* is ``None``, the value of :data:`~cocotb.simtime.default_round_mode` is used.

    Returns:
        The value scaled by the difference in units.

    .. versionadded:: 2.0
    """
    if to == "step":
        return _get_sim_steps(value, unit, round_mode=round_mode)
    elif unit == "step":
        return float(_ldexp10(value, time_precision - _get_log_time_scale(to)))
    else:
        return float(
            _ldexp10(value, _get_log_time_scale(unit) - _get_log_time_scale(to))
        )


@overload
def get_sim_time(unit: Literal["step"] = "step", *, units: None = None) -> int: ...


@overload
def get_sim_time(
    unit: Literal["fs", "ps", "ns", "us", "ms", "sec"], *, units: None = None
) -> float: ...


def get_sim_time(unit: TimeUnit = "step", *, units: None = None) -> float:
    """Retrieve the simulation time from the simulator.

    Args:
        unit: String specifying the unit of the result
            (one of ``'step'``, ``'fs'``, ``'ps'``, ``'ns'``, ``'us'``, ``'ms'``, ``'sec'``).
            ``'step'`` will return the raw simulation time.

            .. versionchanged:: 2.0
                Passing ``None`` as the *unit* argument was removed, use ``'step'`` instead.

            .. versionchanged:: 2.0
                Renamed from ``units``.

    Raises:
        ValueError: If *unit* is not a valid unit.

    Returns:
        The simulation time in the specified unit.

    .. versionchanged:: 1.6
        Support ``'step'`` as the the *unit* argument to mean "simulator time step".

    .. versionchanged:: 2.0
        Moved from :mod:`cocotb.utils` to :mod:`cocotb.simtime`.
    """
    if units is not None:
        warnings.warn(
            "The 'units' argument has been renamed to 'unit'.",
            DeprecationWarning,
            stacklevel=2,
        )
        unit = units
    timeh, timel = cocotb.simulator.get_sim_time()
    steps = timeh << 32 | timel
    return _get_time_from_sim_steps(steps, unit) if unit != "step" else steps


@overload
def _ldexp10(frac: float, exp: int) -> float: ...


@overload
def _ldexp10(frac: Fraction, exp: int) -> Fraction: ...


@overload
def _ldexp10(frac: Decimal, exp: int) -> Decimal: ...


def _ldexp10(frac: float | Fraction | Decimal, exp: int) -> float | Fraction | Decimal:
    """Like :func:`math.ldexp`, but base 10."""
    # using * or / separately prevents rounding errors if `frac` is a
    # high-precision type
    if exp > 0:
        return frac * (10**exp)
    else:
        return frac / (10**-exp)


def _get_time_from_sim_steps(
    steps: int,
    unit: TimeUnit,
) -> float:
    if unit == "step":
        return steps
    return _ldexp10(steps, time_precision - _get_log_time_scale(unit))


def _get_sim_steps(
    time: float | Fraction | Decimal,
    unit: TimeUnit = "step",
    *,
    round_mode: RoundMode | None = None,
) -> int:
    if round_mode is None:
        round_mode = default_round_mode
    result: float | Fraction | Decimal
    if unit != "step":
        result = _ldexp10(time, _get_log_time_scale(unit) - time_precision)
    else:
        result = time

    if round_mode == "error":
        result_rounded = floor(result)
        if result_rounded != result:
            raise ValueError(
                f"Unable to accurately represent {time}({unit}) with the simulator precision of 1e{time_precision}"
            )
    elif round_mode == "ceil":
        result_rounded = ceil(result)
    elif round_mode == "round":
        result_rounded = round(result)
    elif round_mode == "floor":
        result_rounded = floor(result)
    else:
        raise ValueError(f"Invalid round_mode specifier: {round_mode}")

    return result_rounded


@cache
def _get_log_time_scale(unit: Literal["fs", "ps", "ns", "us", "ms", "sec"]) -> int:
    """Retrieve the ``log10()`` of the scale factor for a given time unit.

    Args:
        unit: String specifying the unit
            (one of ``'fs'``, ``'ps'``, ``'ns'``, ``'us'``, ``'ms'``, ``'sec'``).

            .. versionchanged:: 2.0
                Renamed from ``units``.

    Raises:
        ValueError: If *unit* is not a valid unit.

    Returns:
        The ``log10()`` of the scale factor for the time unit.
    """
    scale = {"fs": -15, "ps": -12, "ns": -9, "us": -6, "ms": -3, "sec": 0}

    unit_lwr = unit.lower()
    if unit_lwr not in scale:
        raise ValueError(f"Invalid unit ({unit}) provided")
    else:
        return scale[unit_lwr]


time_precision: int = _get_log_time_scale("fs")
"""The precision of time in the current simulation.

The value is seconds in powers of tens,
i.e. ``-15`` is ``10**-15`` seconds or 1 femtosecond.

.. versionadded:: 2.0
"""


default_round_mode: RoundMode = "error"
"""The default rounding mode for conversions and :class:`~cocotb.triggers.Timer`.

Defaults to ``'error'``.
Valid values are ``'error'``, ``'ceil'``, ``'round'``, and ``'floor'``.

.. versionadded:: 2.2
"""


report_precision: TimeUnit = "ns"
"""The precision used for reporting simulation time.

Defaults to ``'ns'`` (nanoseconds).
Valid values are ``'fs'``, ``'ps'``, ``'ns'``, ``'us'``, ``'ms'``, and ``'sec'``.

.. versionadded:: 2.2
"""


def _init() -> None:
    global time_precision
    time_precision = cocotb.simulator.get_precision()

    global default_round_mode
    round_mode_envvar = os.getenv("COCOTB_SIMTIME_DEFAULT_ROUND_MODE", None)
    if round_mode_envvar is not None:
        round_mode_envvar = round_mode_envvar.lower().strip()
        if round_mode_envvar not in ("error", "ceil", "round", "floor"):
            raise ValueError(
                f"Invalid round mode specified in COCOTB_SIMTIME_DEFAULT_ROUND_MODE: {round_mode_envvar}.\n"
                f"Valid values are 'error', 'ceil', 'round', and 'floor'."
            )
        default_round_mode = cast("RoundMode", round_mode_envvar)

    global report_precision
    report_precision_envvar = os.getenv("COCOTB_SIMTIME_REPORT_PRECISION", None)
    if report_precision_envvar is not None:
        report_precision_envvar = report_precision_envvar.lower().strip()
        if report_precision_envvar not in ("fs", "ps", "ns", "us", "ms", "sec"):
            raise ValueError(
                f"Invalid report precision specified in COCOTB_SIMTIME_REPORT_PRECISION: {report_precision_envvar}.\n"
                f"Valid values are 'fs', 'ps', 'ns', 'us', 'ms', and 'sec'."
            )
        report_precision = cast("TimeUnit", report_precision_envvar)
