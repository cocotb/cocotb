# Copyright cocotb contributors
# Copyright (c) 2013 Potential Ventures Ltd
# Copyright (c) 2013 SolarFlare Communications Inc
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import ctypes
import os
from logging import Logger, getLogger
from pathlib import Path
from types import SimpleNamespace

# For loading cocotb while not in a simulator, we need to preload libgpi (POSIX), or
# use os.add_dll_directory (Windows), so the GPI library is available before we import
# the simulator module.
_libs_dir = Path(__file__).resolve().parent / "libs"
if os.name == "nt":
    os.add_dll_directory(_libs_dir)  # type: ignore[attr-defined]
else:
    ctypes.CDLL(str(_libs_dir / "libgpi.so"), mode=ctypes.RTLD_GLOBAL)

from cocotb._decorators import Param, parametrize, skipif, test, xfail  # noqa: E402
from cocotb._test_manager import (  # noqa: E402
    create_task,
    end_test,
    pass_test,
    start,
    start_soon,
)
from cocotb.handle import HierarchyObject, SimHandleBase, _FakeSimHandle  # noqa: E402

from ._version import __version__ as _version  # noqa: E402

__all__ = (
    "RANDOM_SEED",
    "SIM_NAME",
    "SIM_VERSION",
    "Param",
    "__version__",
    "argv",
    "create_task",
    "end_test",
    "is_simulation",
    "log",
    "packages",
    "parametrize",
    "pass_test",
    "plusargs",
    "skipif",
    "start",
    "start_soon",
    "test",
    "top",
    "xfail",
)

# Set __module__ on re-exports
for thing in [
    test,
    parametrize,
    Param,
    skipif,
    xfail,
    start_soon,
    start,
    create_task,
    pass_test,
    end_test,
]:
    thing.__module__ = __name__


__version__: str = _version
"""The version of cocotb."""


log: Logger = getLogger("test")
"""An easily accessible :class:`~logging.Logger` for the user.

This logger defaults to the :data:`logging.INFO` log level.

.. versionchanged:: 2.0
    This was previously the ``"cocotb"`` Logger.
    It is now a Logger under the ``"test"`` namespace.
"""

argv: list[str] = []
"""The argument list as seen by the simulator."""

plusargs: dict[str, bool | str] = {}
"""A dictionary of "plusargs" handed to the simulation.

See :envvar:`COCOTB_PLUSARGS` for details.
"""


class _PackageNamespace(SimpleNamespace):
    def __getitem__(self, name: str, /) -> HierarchyObject:
        return vars(self)[name]


packages = _PackageNamespace()
"""A namespace of package handles, accessible dot syntax or bracket syntax.

This will be populated with handles at test time.

.. code-block:: python

   # Dot syntax
   cocotb.packages.my_pkg.some_parameter.value

   # Bracket syntax
   cocotb.packages["my_lib.my_pkg"].some_parameter.value

Simulators that support VHDL package discovery through VHPI expose package handles under library-qualified keys
(e.g. ``my_lib.my_pkg``).
Use bracket syntax with the library and package name as one key,
for example ``cocotb.packages["my_lib.my_pkg"]``.
Use ``vars(cocotb.packages)`` to see the names and spelling reported by the simulator.

.. versionadded:: 2.0

.. versionadded:: 2.2
    Added support for library-qualified package keys and bracket access syntax.

.. versionadded:: 2.2
    Added support for VHDL package discovery through VHPI.
"""

SIM_NAME: str = ""
"""The product information of the running simulator."""

SIM_VERSION: str = ""
"""The version of the running simulator."""

RANDOM_SEED: int = 0
"""The last value used to seed the global PRNG.

During test collection, this is set to the value provided by :envvar:`COCOTB_RANDOM_SEED`,
if given, or a random value based on the state of the operating system.

During test run, this is set to a new value computed by combining the value used during test collection,
with the full test name (e.g. ``my_test_module.my_test``).
"""

top: SimHandleBase = _FakeSimHandle()
r"""
A handle to the :envvar:`COCOTB_TOPLEVEL` entity/module.

This is equivalent to the :term:`DUT` parameter given to cocotb tests, so it can be used wherever that variable can be used.
It is particularly useful for extracting information about the :term:`DUT` in module-level class and function definitions;
and in parameters to :class:`.TestFactory`\ s.
"""

tops: dict[str, SimHandleBase] = {}
"""A dictionary of top-level module name to :class:`module handle <cocotb.handles.HierarchyObject>` including :data:`cocotb.top`.

.. versionadded: 2.1
"""

is_simulation: bool = False
"""``True`` if cocotb was loaded in a simulation."""
