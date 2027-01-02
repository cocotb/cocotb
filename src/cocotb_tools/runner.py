# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

"""Build HDL and run cocotb tests."""

# TODO: maybe do globbing and expanduser/expandvars in --include, --vhdl-sources, --verilog-sources
# TODO: create a short README and a .gitignore (content: "*") in both build_dir and test_dir? (Some other tools do this.)
# TODO: support timescale on all simulators
# TODO: support custom dependencies
from __future__ import annotations

import logging
import multiprocessing
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import warnings
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from functools import cached_property
from itertools import chain
from pathlib import Path
from typing import (
    Any,
    ClassVar,
    Generic,
    TextIO,
    TypeVar,
    Union,
)

import find_libpython

import cocotb_previews
import cocotb_tools.config
from cocotb.types._logic import Logic
from cocotb.types._logic_array import LogicArray
from cocotb_tools import _env
from cocotb_tools.check_results import get_results
from cocotb_tools.sim_versions import NvcVersion

if sys.version_info >= (3, 10):
    from typing import TypeAlias

PathLike: TypeAlias = Union["os.PathLike[str]", str]
"A path that can be passed to :class:`pathlib.Path` or :func:`open`"

_Command: TypeAlias = list[str]


MAX_PARALLEL_BUILD_JOBS: int = 4
"""The maximum number of parallel build threads in calls to :meth:`.Runner.build`.

If the number of CPU cores is less than this value, it uses the CPU core count.
Set this variable to globally change the number of parallel build jobs.
"""


def _get_max_parallel_build_jobs() -> int:
    return min(MAX_PARALLEL_BUILD_JOBS, multiprocessing.cpu_count())


_magic_re = re.compile(r"([\\{}])")
_space_re = re.compile(r"([\s])", re.ASCII)


def _as_tcl_value(value: str) -> str:
    # add '\' before special characters and spaces
    value = _magic_re.sub(r"\\\1", value)
    value = value.replace("\n", r"\n")
    value = _space_re.sub(r"\\\1", value)
    if value[:1] == '"':
        value = "\\" + value

    return value


_sv_escapes = {
    "\n": "\\n",
    "\t": "\\t",
    "\\": "\\\\",
    '"': '\\"',
    "\v": "\\v",
    "\f": "\\f",
    "\xff": "\\xFF",
}
for i in range(32):
    if chr(i) not in _sv_escapes:
        _sv_escapes[chr(i)] = f"\\x{i:02x}"

_sv_escape_translate_table = str.maketrans(_sv_escapes)


def _sv_escape_string(value: str) -> str:
    if any(ord(c) >= 128 for c in value):
        warnings.warn(
            f"String {value!r} contains non-ASCII characters which may not be supported in SystemVerilog",
            stacklevel=1,
        )
    return '"' + value.translate(_sv_escape_translate_table) + '"'


_vhdl_escape_translate_table = str.maketrans({'"': '""'})


def _vhdl_escape_string(value: str) -> str:
    if any(ord(c) < 32 or ord(c) >= 127 for c in value):
        warnings.warn(
            f"String {value!r} contains control characters which may not be supported in VHDL",
            stacklevel=1,
        )
    return '"' + value.translate(_vhdl_escape_translate_table) + '"'


def as_sv_literal(value: int | float | bool | str | LogicArray | Logic) -> str:
    """Convert a Python object into a SystemVerilog literal."""
    if isinstance(value, bool):
        return "1'b1" if value else "1'b0"
    elif isinstance(value, (int, float)):
        return str(value)
    elif isinstance(value, (LogicArray, Logic)):
        value_str = str(value)
        if any(c not in {"0", "1", "X", "Z"} for c in value_str):
            raise ValueError(f"Invalid logic value: {value}")
        return f"{len(value_str)}'b{value_str}"
    elif isinstance(value, str):
        return _sv_escape_string(value)
    else:
        raise TypeError(
            f"Cannot convert {type(value).__name__} to SystemVerilog literal"
        )


def as_vhdl_literal(value: int | float | bool | str | LogicArray | Logic) -> str:
    """Convert a Python object into a VHDL literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    elif isinstance(value, (int, float, LogicArray, Logic)):
        return str(value)
    elif isinstance(value, str):
        return _vhdl_escape_string(value)
    else:
        raise TypeError(f"Cannot convert {type(value).__name__} to VHDL literal")


def _shlex_join(split_command: Iterable[str]) -> str:
    """
    Return a shell-escaped string from *split_command*
    This is here more for compatibility purposes
    """
    return " ".join(shlex.quote(arg) for arg in split_command)


_T = TypeVar("_T")


class _Tag(Generic[_T]):
    def __init__(self, value: _T) -> None:
        self.value = value

    def __repr__(self) -> str:
        return f"{type(self).__qualname__}({self.value!r})"


class _ValueAndTag(Generic[_T]):
    def __init__(self, value: _T, tag: type[_Tag]) -> None:
        self.value = value
        self.tag = tag


class _ValueAndOptionalTag(Generic[_T]):
    def __init__(self, value: _T, tag: type[_Tag] | None) -> None:
        self.value = value
        self.tag = tag


class VHDL(_Tag):
    """Tags source files and build arguments to :meth:`Runner.build() <cocotb_tools.runner.Runner.build>` as VHDL-specific."""


class Verilog(_Tag):
    """Tags source files and build arguments to :meth:`Runner.build() <cocotb_tools.runner.Runner.build>` as Verilog-specific."""


class VerilatorControlFile(_Tag):
    """Tags source files to :meth:`Runner.build() <cocotb_tools.runner.Runner.build>` as Verilator control files."""


_verilog_extensions = (".v", ".sv", ".vh", ".svh")
_vhdl_extensions = (".vhd", ".vhdl")


def _determine_file_type(
    filename: PathLike,
) -> type[Verilog | VHDL | VerilatorControlFile]:
    ext = Path(filename).suffix
    if ext in _verilog_extensions:
        return Verilog
    elif ext in _vhdl_extensions:
        return VHDL
    elif ext == ".vlt":
        return VerilatorControlFile
    else:
        raise ValueError(
            f"Can't determine source file type of {filename}. Use the `VHDL`, `Verilog`, or `VerilatorControlFile` tags."
        )


class Runner(ABC):
    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {}

    # Stack level of the caller of build() for the warnings in it.
    # Subclasses that override build() and call super().build() add one.
    _build_stacklevel: ClassVar[int] = 2

    def __init__(self) -> None:
        self._simulator_in_path()

        self.env: dict[str, str] = {}

        # for running test() independently of build()
        self.build_dir: Path | None = (
            None
            if cocotb_previews.is_enabled(cocotb_previews.Feature.RUNNER_TEMP_BUILD_DIR)
            else get_abs_path("sim_build")
        )
        self.parameters: Mapping[str, object] = {}
        self._build_args: list[_ValueAndOptionalTag] = []
        self.elab_args: list[str] = []
        self._wave_file: Path | None = None

        self.log = logging.getLogger(type(self).__qualname__)
        self.log.setLevel(logging.INFO)

    @abstractmethod
    def _simulator_in_path(self) -> None:
        """Raise exception if the simulator executable does not exist in :envvar:`PATH`.

        Raises:
            SystemExit: Simulator executable does not exist in :envvar:`PATH`.
        """

    def _check_hdl_toplevel_lang(
        self, hdl_toplevel_lang: str | None
    ) -> tuple[str, set[str]]:
        """Return *hdl_toplevel_lang* and remaining languages required by the sources if supported by the simulator.

        Raises:
            ValueError: *hdl_toplevel_lang* is not supported by the simulator.
        """
        source_langs: set[str] = set()
        for source in chain(self._sources, self._vhdl_sources, self._verilog_sources):
            if source.tag is VHDL:
                source_langs.add("vhdl")
            elif source.tag is Verilog:
                source_langs.add("verilog")

        if hdl_toplevel_lang is None:
            if len(source_langs) == 1:
                (hdl_toplevel_lang,) = source_langs
            else:
                raise ValueError(
                    "Must specify 'hdl_toplevel_lang' in mixed-language simulation"
                )
        elif hdl_toplevel_lang not in type(self).supported_gpi_interfaces:
            raise ValueError(
                f"{type(self).__qualname__} does not support {hdl_toplevel_lang!r}."
            )

        for lang in source_langs:
            if lang not in type(self).supported_gpi_interfaces:
                raise ValueError(
                    f"{type(self).__qualname__} does not support {lang!r}."
                )

        source_langs.remove(hdl_toplevel_lang)

        return hdl_toplevel_lang, source_langs

    def _default_gpi_interface(self, lang: str) -> str:
        """Return the GPI interface to use for *lang* if none was given explicitly.

        For VHDL, the :make:var:`VHDL_GPI_INTERFACE` environment variable selects
        the interface if set, like in the Makefile flow.
        """
        supported = self.supported_gpi_interfaces[lang]
        if lang == "vhdl":
            env_intf = os.getenv("VHDL_GPI_INTERFACE", "").strip()
            if env_intf:
                if env_intf not in supported:
                    raise ValueError(
                        f"VHDL_GPI_INTERFACE={env_intf!r} is not supported by "
                        f"{type(self).__qualname__}; supported values for VHDL "
                        f"are: {', '.join(supported)}"
                    )
                return env_intf
        return supported[0]

    def _set_env_common(self) -> None:
        self.env.update(os.environ)

        bootstrap_entries: list[str] = []

        if "COCOTB_BOOTSTRAP" not in self.env:
            bootstrap_entries.append(cocotb_tools.config.gpi_entry_point())

            # Ensure libpython is loaded before the PyGPI entry point.
            if (libpython_loc := self.env.get("LIBPYTHON_LOC")) is not None:
                bootstrap_entries.append(
                    cocotb_tools.config.bootstrap_entry(libpython_loc)
                )
            else:
                libpython_path = find_libpython.find_libpython()
                if libpython_path is None:
                    raise ValueError(
                        "Unable to find libpython, please make sure the appropriate libpython is installed"
                    )
                bootstrap_entries.append(
                    cocotb_tools.config.bootstrap_entry(libpython_path)
                )

        # TODO the following line reappends the path on every call to build() or test(). This needs to not be an attribute.
        # Most of the stuff on this class really shouldn't be an attribute, but that's a non-trivial and API-breaking refactor.
        self.env["PATH"] += os.pathsep + str(cocotb_tools.config.libs_dir)
        self.env["PYTHONPATH"] = os.pathsep.join(sys.path)
        self.env["PYGPI_PYTHON_BIN"] = sys.executable
        if "COCOTB_BOOTSTRAP" not in self.env:
            bootstrap_entries.append(cocotb_tools.config.pygpi_entry_point())
            self.env["COCOTB_BOOTSTRAP"] = os.pathsep.join(bootstrap_entries)

    def _set_env_build(self) -> None:
        self._set_env_common()

    def _set_env_test(self) -> None:
        """Set environment variables for sub-processes."""
        self._set_env_common()

        # The NVC simulator allows specifying the top unit as {entity}-{arch}.
        # The architecture is needed during elaboration, but when finding the root handle
        # we only need the entity name, so strip off the architecture if present.
        self.env["COCOTB_TOPLEVEL"] = self.sim_hdl_toplevel.split("-")[0]
        self.env["COCOTB_TEST_MODULES"] = self.test_module
        self.env["TOPLEVEL_LANG"] = self.hdl_toplevel_lang

    @abstractmethod
    def _build_command(self) -> Sequence[_Command]:
        """Return command to build the HDL sources."""

    @abstractmethod
    def _test_command(self) -> Sequence[_Command]:
        """Return command to run a test."""

    def _use_external_viewer(self) -> bool:
        """Return if an external viewer should be called after simulation when ``gui=True``."""
        return False

    def _waves_file(self) -> Path | None:
        """Return file name of the generated waveform file for use with external viewer."""
        return None

    def build(
        self,
        hdl_library: str = "top",
        verilog_sources: Sequence[PathLike | Verilog] = [],
        vhdl_sources: Sequence[PathLike | VHDL] = [],
        sources: Sequence[PathLike | VHDL | Verilog | VerilatorControlFile] = [],
        includes: Sequence[PathLike] = [],
        defines: Mapping[str, object] = {},
        parameters: Mapping[str, object] = {},
        build_args: Sequence[str | VHDL | Verilog] = [],
        hdl_toplevel: str | None = None,
        always: bool = False,
        build_dir: PathLike | None = None,
        cwd: PathLike | None = None,
        clean: bool = False,
        verbose: bool = False,
        timescale: tuple[str, str] | None = None,
        waves: bool = False,
        wave_file: PathLike | None = None,
        log_file: PathLike | None = None,
        *,
        elab_args: Sequence[str] = (),
    ) -> None:
        """Build the HDL sources.

        With mixed language simulators, *sources* will be built,
        followed by *vhdl_sources*, then *verilog_sources*.
        With simulators that only support either VHDL or Verilog, *sources* will be built,
        followed by *vhdl_sources* and *verilog_sources*, respectively.

        If your source files use an atypical file extension,
        use :class:`VHDL`, :class:`Verilog`, or :class:`VerilatorControlFile`
        to tag the path as a VHDL, Verilog, or Verilator control file source file, respectively.
        If the filepaths aren't tagged, the extension is used to determine if they are VHDL or Verilog files.

        +----------+------------------------------------+
        | Language | File Extensions                    |
        +==========+====================================+
        | VHDL     | ``.vhd``, ``.vhdl``                |
        +----------+------------------------------------+
        | Verilog  | ``.v``, ``.sv``, ``.vh``, ``.svh`` |
        +----------+------------------------------------+


        .. code-block:: python

            runner.build(
                sources=[
                    VHDL("/my/file.is_actually_vhdl"),
                    Verilog("/other/file.verilog"),
                ],
            )

        The same tagging works for *build_args*.
        Tagged *build_args* only supply that option to the compiler when building the source file for the tagged language.
        Non-tagged *build_args* are supplied when compiling any language.

        Args:
            hdl_library: The library name to compile into.
            verilog_sources: Verilog source files to build.
            vhdl_sources: VHDL source files to build.
            sources: Language-agnostic list of source files to build.
            includes: Verilog include directories.
            defines: Defines to set.

                String values are not quoted or escaped automatically, but taken literally to allow for manual formatting.
                Any non-string values are converted to strings with the default formatter.
            parameters: Verilog parameters or VHDL generics.
            build_args: Extra build arguments for the simulator.
            elab_args: Arguments for elaborating the toplevel.
                Simulators that elaborate during :meth:`test` use these if not overridden in the call to :meth:`test`.

                .. versionadded:: 2.2

            hdl_toplevel: The name of the HDL toplevel module.
            always: Always run the build step.
            build_dir: Directory to run the build step in.

                Defaults to ``sim_build``.
                With :data:`~cocotb_previews.Feature.RUNNER_TEMP_BUILD_DIR` enabled,
                defaults to the previous build directory, or a new temporary directory
                if no build directory has been set.
            cwd: Directory to execute the build command(s) in. Defaults to *build_dir*.
            clean: Delete *build_dir* before building.
            verbose: Enable verbose messages.
            timescale: Tuple containing time unit and time precision for simulation.
            waves: Record signal traces. Overridden by the :envvar:`WAVES` environment variable.
            wave_file: File to write signal traces to. Format is inferred from the file extension where supported.
            log_file: File to write the build log to.

        .. deprecated:: 2.0

            Uses of the *verilog_sources* and *vhdl_sources* parameters should be replaced with the language-agnostic *sources* argument.

        .. versionchanged:: 2.0
            *defines* are implicitly converted to HDL literals.

        .. versionchanged:: 2.0
            *defines* are no longer implicitly converted to HDL literals.
            Users must explicitly call :func:`~cocotb_tools.runner.as_vhdl_literal` or
            :func:`~cocotb_tools.runner.as_sv_literal` to convert Python values to HDL literals.

        .. versionchanged:: 2.2
            With the :data:`~cocotb_previews.Feature.RUNNER_TEMP_BUILD_DIR` preview enabled,
            the first build with no *build_dir* set creates a uniquely named directory
            with the prefix ``sim_build_`` in the default temporary directory
            (see :func:`tempfile.gettempdir`).
            Subsequent builds reuse the directory unless *build_dir* is explicitly set.
        """
        # We don't get anything by printing this if the build fails
        __tracebackhide__ = True

        self.clean: bool = clean

        # note: to avoid mutating argument defaults, we ensure that no value
        # is written without a copy. This is much more concise and leads to
        # a better docstring than using `None` as a default in the parameters
        # list.
        self.hdl_library: str = hdl_library
        if verilog_sources:
            warnings.warn(
                "Simulator.build *verilog_sources* parameter is deprecated. Use the language-agnostic *sources* parameter instead.",
                DeprecationWarning,
                stacklevel=self._build_stacklevel,
            )
        self._set_verilog_sources(verilog_sources)
        if vhdl_sources:
            warnings.warn(
                "Simulator.build *vhdl_sources* parameter is deprecated. Use the language-agnostic *sources* parameter instead.",
                DeprecationWarning,
                stacklevel=self._build_stacklevel,
            )
        self._set_vhdl_sources(vhdl_sources)
        self._set_sources(sources)
        self.includes: list[Path] = [
            get_abs_path(include_dir) for include_dir in includes
        ]
        self.defines = dict(defines)
        self.parameters = dict(parameters)
        self._set_build_args(build_args)
        self.elab_args = list(elab_args)
        self.always: bool = always
        self.hdl_toplevel: str | None = hdl_toplevel
        self.verbose: bool = verbose
        self.timescale: tuple[str, str] | None = timescale
        self.log_file: PathLike | None = log_file
        self.waves = _env.get_bool("WAVES", waves)
        self._wave_file = Path(wave_file) if wave_file is not None else None

        self._set_env_build()

        if build_dir is None and not cocotb_previews.is_enabled(
            cocotb_previews.Feature.RUNNER_TEMP_BUILD_DIR
        ):
            build_dir = "sim_build"
        if build_dir is not None:
            self.build_dir = get_abs_path(build_dir)

        if self.build_dir is not None:
            if self.clean:
                self.rm_build_folder(self.build_dir)
                self.always = True
            self.build_dir.mkdir(parents=True, exist_ok=True)
        else:
            self.build_dir = Path(tempfile.mkdtemp(prefix="sim_build_"))

        self.cwd = self.build_dir if cwd is None else cwd
        cmds: Sequence[_Command] = self._build_command()
        self._execute(cmds, cwd=self.cwd)

    def test(
        self,
        test_module: str | Sequence[str],
        hdl_toplevel: str,
        hdl_toplevel_library: str = "top",
        hdl_toplevel_lang: str | None = None,
        gpi_interfaces: Sequence[str] | None = None,
        testcase: str | Sequence[str] | None = None,
        seed: str | int | None = None,
        elab_args: Sequence[str] | None = None,
        test_args: Sequence[str] = [],
        plusargs: Sequence[str] = [],
        extra_env: Mapping[str, str] = {},
        waves: bool = False,
        wave_file: PathLike | None = None,
        gui: bool = False,
        parameters: Mapping[str, object] | None = None,
        build_dir: PathLike | None = None,
        test_dir: PathLike | None = None,
        results_xml: str | None = None,
        pre_cmd: Sequence[str] | None = None,
        verbose: bool = False,
        timescale: tuple[str, str] | None = None,
        log_file: PathLike | None = None,
        test_filter: str | None = None,
    ) -> Path:
        """Run the tests.

        Args:
            test_module: Name(s) of the Python module(s) containing the tests to run.
                Can be a comma-separated list.
            hdl_toplevel: Name of the HDL toplevel module.
            hdl_toplevel_library: The library name for HDL toplevel module.
            hdl_toplevel_lang: Language of the HDL toplevel module.
            gpi_interfaces: List of GPI interfaces to use, with the first one being the entry point.
                If not set, the default interface of the simulator is used for each language of the design.
                For VHDL, the :make:var:`VHDL_GPI_INTERFACE` environment variable overrides that default.
            testcase: Name(s) of a specific testcase(s) to run.
                If not set, run all testcases found in *test_module*.
                Can be a comma-separated list.
            seed: A specific random seed to use.
            elab_args: Arguments for elaborating the toplevel.
                If the simulator elaborates during this run, use these instead of the ``elab_args`` from :meth:`build`;
                otherwise, this has no effect.

                .. versionadded:: 2.0

            test_args: A list of extra arguments for the simulator.
            plusargs: 'plusargs' to set for the simulator.
            extra_env: Extra environment variables to set.
            waves: Record signal traces. Overridden by the :envvar:`WAVES` environment variable.
            wave_file: File to write signal traces to. Format is inferred from the file extension where supported.
            gui: Run with simulator GUI. Overridden by the :envvar:`GUI` environment variable.
            parameters: Verilog parameters or VHDL generics.
                String values are not quoted or escaped automatically, but taken literally to allow for manual formatting.
                Any non-string values are converted to strings with the default formatter.
            build_dir: Directory the build step has been run in.

                Defaults to the directory used by :meth:`build`, or ``sim_build`` if :meth:`build` has not been called.
                With :data:`~cocotb_previews.Feature.RUNNER_TEMP_BUILD_DIR` enabled,
                this must be set if :meth:`build` has not been called.
            test_dir: Directory to run the tests in.
            results_xml: Name of xUnit XML file to store test results in.
                If an absolute path is provided it will be used as-is,
                :file:`{build_dir}/results.xml` otherwise.
                This argument should not be set when run with ``pytest``.
            verbose: Enable verbose messages.
            pre_cmd: Commands to run before simulation begins.
                Typically Tcl commands for simulators that support them.
            timescale: Tuple containing time unit and time precision for simulation.
            log_file: File to write the test log to.
            test_filter: Regular expression which matches test names.
                Only matched tests are run if this argument if given.

        Returns:
            The absolute location of the results XML file which can be
            defined by the *results_xml* argument.
        """
        __tracebackhide__ = True  # Hide the traceback when using pytest

        # note: to avoid mutating argument defaults, we ensure that no value
        # is written without a copy. This is much more concise and leads to
        # a better docstring than using `None` as a default in the parameters
        # list.

        if build_dir is not None:
            self.build_dir = get_abs_path(build_dir)
        elif self.build_dir is None:
            raise RuntimeError(
                "Cannot run test(). Either run the build step first or set the *build_dir* parameter."
            )

        if parameters is not None:
            self.parameters = dict(parameters)

        if test_dir is None:
            self.test_dir = self.build_dir
        else:
            self.test_dir = get_abs_path(test_dir)
        self.test_dir.mkdir(parents=True, exist_ok=True)

        if isinstance(test_module, str):
            self.test_module = test_module
        else:
            self.test_module = ",".join(test_module)

        self.sim_hdl_toplevel = hdl_toplevel
        self.hdl_toplevel_library: str = hdl_toplevel_library
        self.hdl_toplevel_lang, other_langs = self._check_hdl_toplevel_lang(
            hdl_toplevel_lang
        )
        if gpi_interfaces is not None:
            if isinstance(gpi_interfaces, str):
                raise TypeError(
                    f"Expected a Sequence for argument *gpi_interfaces*, got {type(gpi_interfaces).__qualname__}"
                )
            for intf in gpi_interfaces:
                if not any(
                    intf in supported_intfs
                    for supported_intfs in self.supported_gpi_interfaces.values()
                ):
                    raise ValueError(
                        f"gpi_interface {intf!r} is not supported by {type(self).__qualname__}"
                    )
            self.gpi_interfaces = gpi_interfaces
        else:
            # Force language of toplevel to be first in GPI Impl load order.
            self.gpi_interfaces = [self._default_gpi_interface(self.hdl_toplevel_lang)]
            # Add remaining languages GPI Impls in any order.
            for lang in other_langs:
                gpi_if = self._default_gpi_interface(lang)
                if gpi_if not in self.gpi_interfaces:
                    self.gpi_interfaces.append(gpi_if)

        self.pre_cmd = pre_cmd

        if elab_args is not None:
            self.elab_args = list(elab_args)
        self.test_args = list(test_args)
        self.plusargs = list(plusargs)
        self.env = dict(extra_env)

        if testcase is not None:
            if isinstance(testcase, str):
                names = [s.strip() for s in testcase.split(",") if s.strip()]
            else:
                names = list(testcase)
            regex = r"\.(" + "|".join(rf".*{re.escape(name)}" for name in names) + ")$"
            self.env["COCOTB_TEST_FILTER"] = regex

        if test_filter is not None:
            self.env["COCOTB_TEST_FILTER"] = test_filter

        if seed is not None:
            self.env["COCOTB_RANDOM_SEED"] = str(seed)

        self.log_file = log_file
        self.waves = _env.get_bool("WAVES", waves)
        if wave_file is not None:
            self._wave_file = Path(wave_file)
        self.gui = _env.get_bool("GUI", gui)
        self.timescale = timescale

        waves_file: Path | None = self._waves_file() if self.waves else None

        if "COCOTB_RESULTS_ATTACHMENTS" not in self.env:
            attachments: list[Path] = []

            # Prioritize waveform as first over other files like logs
            # So CI environments like GitLab CI use regular expression that will retrieve attachment only on first match
            if waves_file:
                attachments.append(get_abs_path(self.test_dir) / waves_file)

            if self.log_file:
                attachments.append(get_abs_path(self.log_file))

            self.env["COCOTB_RESULTS_ATTACHMENTS"] = ",".join(map(str, attachments))

        if verbose is not None:
            self.verbose = verbose

        # Pytest test name is used by the next couple sections.
        pytest_current_test: str = _env.get_str("PYTEST_CURRENT_TEST")

        if pytest_current_test:
            self.current_test_name = pytest_current_test.rsplit(":", maxsplit=1)[
                -1
            ].split(" ", maxsplit=1)[0]
        else:
            self.current_test_name = "test"

        results_xml_path: None | Path = (
            Path(results_xml) if results_xml is not None else None
        )

        # result.xml filename precedence:
        # 1. absolute path
        # 2. pytest test name
        # 3. relative path
        # 4. default name
        if results_xml_path is not None and results_xml_path.is_absolute():
            results_xml_file = results_xml_path
        elif pytest_current_test:
            if results_xml_path is not None:
                raise NotImplementedError(
                    "Relative result_xml paths aren't supported when using pytest"
                )
            results_xml_file = self.test_dir / f"{self.current_test_name}.result.xml"
        elif results_xml_path is not None:
            results_xml_file = self.test_dir / results_xml_path
        else:
            results_xml_file = self.test_dir / "results.xml"

        with suppress(OSError):
            results_xml_file.unlink()

        # transport the settings to cocotb via environment variables
        self._set_env_test()
        self.env["COCOTB_RESULTS_FILE"] = str(results_xml_file)

        cmds: Sequence[_Command] = self._test_command()
        simulator_exit_code: int = 0
        try:
            self._execute(cmds, cwd=self.test_dir)
        except subprocess.CalledProcessError as e:
            # It is possible for the simulator to fail but still leave results.
            self.log.error("Simulation failed: %d", e.returncode)
            simulator_exit_code = e.returncode

        # Only when running under pytest, check the results file here,
        # potentially raising an exception with failing testcases,
        # otherwise return the results file for later analysis.
        if pytest_current_test:
            try:
                (num_tests, num_failed) = get_results(results_xml_file)
            except RuntimeError as e:
                self.log.error("%s", e.args[0])
                sys.exit(simulator_exit_code)
            else:
                if num_failed:
                    self.log.error(
                        "ERROR: Failed %d of %d tests.", num_failed, num_tests
                    )
                    sys.exit(1 if simulator_exit_code == 0 else simulator_exit_code)

        if simulator_exit_code != 0:
            sys.exit(simulator_exit_code)

        if pytest_current_test and self._use_external_viewer() and self.gui:
            viewer: str = _env.get_str("COCOTB_WAVEFORM_VIEWER")
            if viewer:
                viewer_path = shutil.which(viewer)
                if viewer_path is None:
                    raise ValueError(f"Cannot find {viewer} in the system path")
            else:
                viewer_path = shutil.which("surfer")
                if viewer_path is None:
                    viewer_path = shutil.which("gtkwave")
            if viewer_path is None:
                raise SystemError(
                    "Cannot find any viewer (surfer or gtkwave) in the system path"
                )

            subprocess.run(
                [str(viewer_path), str(self._waves_file())],
                cwd=self.test_dir,
                check=True,
                shell=False,
            )

        self.log.info("Results file: %s", results_xml_file)
        return results_xml_file

    @abstractmethod
    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        """Return simulator-specific formatted option strings with *includes* directories."""

    @abstractmethod
    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        """Return simulator-specific formatted option strings with *defines* macros."""

    @abstractmethod
    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        """Return simulator-specific formatted option strings with *parameters*/generics."""

    def _execute(self, cmds: Sequence[_Command], cwd: PathLike) -> None:
        __tracebackhide__ = True  # Hide the traceback when using PyTest.

        if self.log_file is None:
            self._execute_cmds(cmds, cwd)
        else:
            with open(self.log_file, "w") as f:
                self._execute_cmds(cmds, cwd, f)

    def _execute_cmds(
        self, cmds: Sequence[_Command], cwd: PathLike, stdout: TextIO | None = None
    ) -> None:
        __tracebackhide__ = True  # Hide the traceback when using PyTest.

        for cmd in cmds:
            self.log.info("Running command %s in directory %s", _shlex_join(cmd), cwd)

            # TODO: create a thread to handle stderr and log as error?
            # TODO: log forwarding

            stderr = None if stdout is None else subprocess.STDOUT
            result = subprocess.run(
                cmd, cwd=cwd, env=self.env, check=False, stdout=stdout, stderr=stderr
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"Command failed with return code: {result.returncode}"
                )

    def rm_build_folder(self, build_dir: Path) -> None:
        if build_dir.is_dir():
            self.log.info("Removing: %s", build_dir)
            shutil.rmtree(build_dir, ignore_errors=True)

    @property
    def verilog_sources(self) -> list[Path]:
        return [source.value for source in self._verilog_sources]

    @verilog_sources.setter
    def verilog_sources(self, value: list[Path]) -> None:
        self._set_verilog_sources(value)

    def _set_verilog_sources(
        self, sources: Sequence[PathLike | Verilog | VerilatorControlFile]
    ) -> None:
        verilog_sources: list[_ValueAndTag] = []
        for source in sources:
            if isinstance(source, _Tag):
                if isinstance(source, (Verilog, VerilatorControlFile)):
                    abs_path = get_abs_path(source.value)
                    verilog_sources.append(_ValueAndTag(abs_path, type(source)))
                else:
                    raise ValueError(f"Unsupported file type: {source}")
            else:
                tag = _determine_file_type(source)
                abs_path = get_abs_path(source)
                verilog_sources.append(_ValueAndTag(abs_path, tag))
        self._verilog_sources = verilog_sources

    @property
    def vhdl_sources(self) -> list[Path]:
        return [source.value for source in self._vhdl_sources]

    @vhdl_sources.setter
    def vhdl_sources(self, value: list[Path]) -> None:
        self._set_vhdl_sources(value)

    def _set_vhdl_sources(self, sources: Sequence[PathLike | VHDL]) -> None:
        vhdl_sources: list[_ValueAndTag] = []
        for source in sources:
            if isinstance(source, _Tag):
                if isinstance(source, VHDL):
                    abs_path = get_abs_path(source.value)
                    vhdl_sources.append(_ValueAndTag(abs_path, type(source)))
                else:
                    raise ValueError(f"Unsupported file type: {source}")
            else:
                tag = _determine_file_type(source)
                abs_path = get_abs_path(source)
                vhdl_sources.append(_ValueAndTag(abs_path, tag))
        self._vhdl_sources = vhdl_sources

    @property
    def sources(self) -> list[Path]:
        return [source.value for source in self._sources]

    @sources.setter
    def sources(self, value: list[Path]) -> None:
        self._set_sources(value)

    def _set_sources(
        self, sources: Sequence[PathLike | Verilog | VHDL | VerilatorControlFile]
    ) -> None:
        sources_: list[_ValueAndTag] = []
        for source in sources:
            if isinstance(source, _Tag):
                if isinstance(source, (Verilog, VHDL, VerilatorControlFile)):
                    abs_path = get_abs_path(source.value)
                    sources_.append(_ValueAndTag(abs_path, type(source)))
                else:
                    raise ValueError(f"Unsupported file type: {source}")
            else:
                tag = _determine_file_type(source)
                abs_path = get_abs_path(source)
                sources_.append(_ValueAndTag(abs_path, tag))
        self._sources = sources_

    @property
    def build_args(self) -> list[str]:
        return [arg.value for arg in self._build_args]

    @build_args.setter
    def build_args(self, value: list[str]) -> None:
        self._set_build_args(value)

    def _set_build_args(self, build_args: Sequence[str | Verilog | VHDL]) -> None:
        build_args_: list[_ValueAndOptionalTag] = []
        for build_arg in build_args:
            if isinstance(build_arg, _Tag):
                if isinstance(build_arg, (Verilog, VHDL)):
                    build_args_.append(
                        _ValueAndOptionalTag(build_arg.value, type(build_arg))
                    )
                else:
                    raise ValueError(f"Unsupported tag type: {build_arg}")
            else:
                build_args_.append(_ValueAndOptionalTag(build_arg, None))
        self._build_args = build_args_

    def _get_sim_cmd_prefix(self) -> list[str]:
        sim_cmd_prefix_str = os.getenv("SIM_CMD_PREFIX")
        if sim_cmd_prefix_str:
            return sim_cmd_prefix_str.split()
        else:
            return []

    def _get_sim_cmd_suffix(self) -> list[str]:
        sim_cmd_suffix_str = os.getenv("SIM_CMD_SUFFIX")
        if sim_cmd_suffix_str:
            return sim_cmd_suffix_str.split()
        else:
            return []


def outdated(output: Path, dependencies: Iterable[Path]) -> bool:
    """Return ``True`` if any source files in *dependencies* are newer than the *output* directory.

    Returns:
        ``True`` if any source files are newer, ``False`` otherwise.
    """

    if not output.is_file():
        return True

    output_mtime = output.stat().st_mtime

    dep_mtime = 0.0
    for dependency in dependencies:
        mtime = dependency.stat().st_mtime
        dep_mtime = max(mtime, dep_mtime)

    return dep_mtime > output_mtime


def get_abs_path(path: PathLike) -> Path:
    """Return *path* in absolute form."""

    path = Path(path)
    if path.is_absolute():
        return path.resolve()
    else:
        return Path(Path.cwd() / path).resolve()


class Icarus(Runner):
    """Implementation of :class:`Runner` for Icarus Verilog.

    .. admonition:: Simulator-specific Usage

       * ``hdl_toplevel`` argument to :meth:`~Runner.build` is *required*.
       * ``waves=True`` *must* be given to :meth:`~Runner.build` if either ``waves`` or ``gui`` are to be used during :meth:`~Runner.test`.
       * ``timescale`` argument to :meth:`~Runner.build` must be given to support dumping the command file.
       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {"verilog": ["vpi"]}

    def _simulator_in_path(self) -> None:
        if shutil.which("iverilog") is None:
            raise SystemExit("ERROR: iverilog executable not found!")

    def _set_env_test(self) -> None:
        super()._set_env_test()
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("icarus", "vpi")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"-I{include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"-D{name}={value}" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [
            f"-P{self.hdl_toplevel}.{name}={value}"
            for name, value in parameters.items()
        ]

    def _use_external_viewer(self) -> bool:
        return True

    def _waves_file(self) -> Path | None:
        if self._wave_file is not None:
            return self._wave_file
        return Path(f"{self.sim_hdl_toplevel}.fst")

    def _create_cmd_file(self) -> None:
        assert self.timescale is not None
        with open(self.cmds_file, "w") as f:
            f.write("+timescale+{}/{}\n".format(*self.timescale))

    def _create_iverilog_dump_file(self) -> None:
        dumpfile_path = _sv_escape_string(
            str(self.build_dir / f"{self.hdl_toplevel}.fst")
        )
        with open(self.iverilog_dump_file, "w") as f:
            f.write("module cocotb_iverilog_dump();\n")
            f.write("initial begin\n")
            f.write("    string dumpfile_path;")
            f.write(
                '    if ($value$plusargs("dumpfile_path=%s", dumpfile_path)) begin\n'
            )
            f.write("        $dumpfile(dumpfile_path);\n")
            f.write("    end else begin\n")
            f.write(f"        $dumpfile({dumpfile_path});\n")
            f.write("    end\n")
            f.write(f"    $dumpvars(0, {self.hdl_toplevel});\n")
            f.write("end\n")
            f.write("endmodule\n")

    @property
    def sim_file(self) -> Path:
        return self.build_dir / "sim.vvp"

    @property
    def iverilog_dump_file(self) -> Path:
        return self.build_dir / "cocotb_iverilog_dump.v"

    @property
    def cmds_file(self) -> Path:
        return self.build_dir / "cmds.f"

    def _build_command(self) -> list[_Command]:
        if self.hdl_toplevel is None:
            raise ValueError("hdl_toplevel argument is required for all Icarus builds")

        sources = self._sources + self._verilog_sources

        for source in sources:
            if source.tag is not Verilog:
                raise ValueError(
                    f"{type(self).__qualname__} only supports Verilog. {str(source.value)!r} cannot be compiled."
                )

        for arg in self._build_args:
            if arg.tag not in (Verilog, None):
                raise ValueError(
                    f"{type(self).__qualname__} only supports Verilog. build_args {arg.value!r} cannot be applied."
                )

        build_args = [arg.value for arg in self._build_args]
        if self.waves:
            self._create_iverilog_dump_file()
            build_args += ["-s", "cocotb_iverilog_dump"]

        if self.timescale is not None:
            self._create_cmd_file()
            build_args += ["-f", str(self.cmds_file)]

        cmds: list[_Command] = []
        if outdated(self.sim_file, (source.value for source in sources)) or self.always:
            cmds = [
                [
                    "iverilog",
                    "-o",
                    str(self.sim_file),
                    "-s",
                    self.hdl_toplevel,
                    "-g2012",
                ]
                + self._get_define_options(self.defines)
                + self._get_include_options(self.includes)
                + self._get_parameter_options(self.parameters)
                + [arg for arg in build_args if type(arg) in (str, Verilog)]
                + self.elab_args
                + [str(source_file.value) for source_file in sources]
                + [
                    str(source_file)
                    for source_file in [self.iverilog_dump_file]
                    if self.waves
                ]
            ]

        else:
            self.log.warning("Skipping compilation of %s", self.sim_file)

        return cmds

    def _test_command(self) -> list[_Command]:
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for Icarus Verilog.")

        plusargs = self.plusargs
        if self.waves or self.gui:
            waves_file = self._waves_file()
            assert waves_file is not None
            ext = waves_file.suffix.lower()
            if ext == ".fst":
                plusargs += ["-fst"]
            elif ext == ".vcd":
                pass
            else:
                raise ValueError(
                    f"Unsupported wave file extension '{ext}' for Icarus. "
                    "Supported extensions: .fst, .vcd"
                )
            if self._wave_file is not None:
                plusargs += [f"+dumpfile_path={waves_file}"]
        else:
            # Disable waveform output
            plusargs += ["-none"]

        return [
            [
                *self._get_sim_cmd_prefix(),
                "vvp",
                "-m",
                cocotb_tools.config.lib_entry("vpi", "icarus"),
                *self.test_args,
                str(self.sim_file),
                *plusargs,
                *self._get_sim_cmd_suffix(),
            ]
        ]


class Questa(Runner):
    """Implementation of :class:`Runner` for Siemens Questa.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``timescale`` argument to :meth:`~Runner.build` or :meth:`~Runner.test`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {
        "verilog": ["vpi"],
        "vhdl": ["fli", "vhpi"],
    }

    def _simulator_in_path(self) -> None:
        if shutil.which("vsim") is None:
            raise SystemExit("ERROR: vsim executable not found!")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"+incdir+{include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"+define+{name}={value}" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f"-g{name}={value}" for name, value in parameters.items()]

    def _build_command(self) -> list[_Command]:
        cmds = []

        cmds.append(["vlib", self.hdl_library])

        verbosity_opts = []
        if not self.verbose:
            verbosity_opts += ["-quiet"]

        vhdl_args = [arg.value for arg in self._build_args if arg.tag in (VHDL, None)]
        verilog_args = [
            arg.value for arg in self._build_args if arg.tag in (Verilog, None)
        ]
        hdl_library = self.hdl_library
        defines = self._get_define_options(self.defines)
        includes = self._get_include_options(self.includes)

        for source in chain(self._sources, self._vhdl_sources, self._verilog_sources):
            if source.tag is VHDL:
                cmds.append(
                    [
                        "vcom",
                        *verbosity_opts,
                        "-work",
                        hdl_library,
                        *vhdl_args,
                        str(source.value),
                    ]
                )
            elif source.tag is Verilog:
                cmds.append(
                    [
                        "vlog",
                        *verbosity_opts,
                        *([] if self.always else ["-incr"]),
                        "-work",
                        hdl_library,
                        "-sv",
                        *defines,
                        *includes,
                        *verilog_args,
                        str(source.value),
                    ]
                )
            else:
                raise ValueError(f"Unsupported file type: {source.value}")

        return cmds

    def _test_command(self) -> list[_Command]:
        cmds = []

        verbosity_opts = []
        if not self.verbose:
            verbosity_opts += ["-quiet"]

        if self.pre_cmd is not None:
            pre_cmd = ["-do", *self.pre_cmd]
        else:
            pre_cmd = []

        do_script = ""
        if self.waves:
            do_script += "log -recursive /*;"

        if not self.gui:
            do_script += "run -all; quit"

        # Keep the design accessible to cocotb through all interfaces; without
        # this, vopt is free to optimize away objects such as unused signals.
        vopt_args = ["-access=rw+/.", *self.elab_args]
        lib_opts = ["-voptargs=" + " ".join(_as_tcl_value(arg) for arg in vopt_args)]

        gpi_if_entry = self.gpi_interfaces[0]
        if gpi_if_entry == "fli":
            lib_opts += [
                "-foreign",
                "cocotb_bootstrap_entry "
                + cocotb_tools.config.lib_entry("fli", "questa"),
            ]
        elif gpi_if_entry == "vhpi":
            lib_opts += [
                "-foreign",
                "cocotb_bootstrap_entry "
                + cocotb_tools.config.lib_entry("vhpi", "questa"),
            ]
        else:
            lib_opts += [
                "-pli",
                cocotb_tools.config.lib_entry("vpi", "questa"),
            ]

        cmds.append(
            [
                *self._get_sim_cmd_prefix(),
                "vsim",
                *verbosity_opts,
                "-gui" if self.gui else "-c",
                "-onfinish",
                "stop" if self.gui else "exit",
                *lib_opts,
                *self.test_args,
                *self._get_parameter_options(self.parameters),
                f"{self.hdl_toplevel_library}.{self.sim_hdl_toplevel}",
                *self.plusargs,
                *pre_cmd,
                "-do",
                do_script,
                *self._get_sim_cmd_suffix(),
            ]
        )

        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl(
            "questa", *self.gpi_interfaces
        )

        # Must add library for mixed language to work correctly
        self.env["COCOTB_TOPLEVEL"] = (
            f"{self.hdl_toplevel_library}.{self.sim_hdl_toplevel}"
        )

        return cmds


class QuestaQIS(Runner):
    """Implementation of :class:`Runner` for the Siemens Questa QIS/qrun flow.

    The build and simulate steps are driven by ``qrun`` using the Questa
    Information System (QIS), rather than by ``vsim`` as in the :class:`Questa`
    runner. The Python runner does not auto-select between the two flows the way
    the ``questa`` Makefile does; select this flow explicitly with
    ``get_runner("questa-qisqrun")``.

    .. admonition:: Simulator-specific Usage

       * ``gui=True`` opens Visualizer in live-simulation mode. The Makefile's
         ``postsim`` GUI mode is not exposed through the runner API.
       * Parameters are applied at build time (baked into the optimized design);
         parameters passed to :meth:`~Runner.test` are ignored. Re-run
         :meth:`~Runner.build` to change them.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {
        "verilog": ["vpi"],
        "vhdl": ["fli", "vhpi"],
    }

    def _simulator_in_path(self) -> None:
        if shutil.which("qrun") is None:
            raise SystemExit("ERROR: qrun executable not found!")

    def test(
        self,
        *args: Any,
        parameters: Mapping[str, object] | None = None,
        **kwargs: Any,
    ) -> Path:
        if parameters:
            warnings.warn(
                "QuestaQIS applies parameters at build time (during -optimize); "
                "parameters passed to test() are ignored. Pass them to build() "
                "instead, and re-run build() to change them.",
                stacklevel=2,
            )
        return super().test(*args, parameters=parameters, **kwargs)

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"+incdir+{include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"+define+{name}={value}" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f"-g{name}={value}" for name, value in parameters.items()]

    @property
    def design_file(self) -> Path:
        return self.build_dir / "design.bin"

    @property
    def wave_file(self) -> Path:
        if self._wave_file is not None:
            return self.test_dir / self._wave_file
        return self.test_dir / "qwave.db"

    @property
    def qrun_outdir(self) -> Path:
        # qrun writes its "version" marker (which -simulate checks to accept an
        # outdir) only when it creates the outdir itself. Place the outdir in a
        # subdirectory of build_dir, in case the provided build_dir already exists.
        return self.build_dir / "qrun_out"

    def _build_command(self) -> list[_Command]:
        verbosity_opts = []
        if not self.verbose:
            verbosity_opts += ["-quiet"]

        # Unlike the vsim-based Questa runner, VHDL/Verilog build-arg tags are
        # not routed to separate compilers here: qrun routes each option to the
        # appropriate compiler (vcom/vlog) by the option itself within the single
        # makelib, so all build args are forwarded together.
        build_args = [arg.value for arg in self._build_args]
        hdl_library = self.hdl_library
        defines = self._get_define_options(self.defines)
        includes = self._get_include_options(self.includes)

        # Single qrun invocation: compile all sources into one library, then
        # optimize. All sources and build args are passed to a single -makelib.
        sources = list(chain(self._sources, self._vhdl_sources, self._verilog_sources))

        # Verilog compile timescale (a VHDL toplevel sets resolution via -t at
        # test time instead).
        timescale_opts: _Command = []
        if self.timescale is not None:
            timescale_opts += ["-timescale", "/".join(self.timescale)]

        cmds = []
        cmds.append(
            [
                "qrun",
                "-optimize",
                "-outdir",
                str(self.qrun_outdir),
                *verbosity_opts,
                "-top",
                f"{self.hdl_library}.{self.hdl_toplevel}",
                "-voptargs=-access=rw+/.",
                "-designfile",
                str(self.design_file),
                "-sv",
                "-makelib",
                hdl_library,
                *[str(source.value) for source in sources],
                *defines,
                *includes,
                *timescale_opts,
                *build_args,
                "-end",
                *self.elab_args,
                *self._get_parameter_options(self.parameters),
            ]
        )
        return cmds

    def _test_command(self) -> list[_Command]:
        cmds = []

        verbosity_opts = []
        if not self.verbose:
            verbosity_opts += ["-quiet"]

        if self.pre_cmd is not None:
            pre_cmd = ["-do", *self.pre_cmd]
        else:
            pre_cmd = []

        do_script = ""
        if self.waves:
            waves_opts = [
                "-qwavedb=+signal+memory=all+class+assertion+uvm_schematic+msg+wavefile="
                + str(self.wave_file),
            ]
        else:
            waves_opts = []

        if not self.gui:
            do_script += "run -all; quit"

        # A VHDL toplevel has no `timescale directive, so the simulator time
        # resolution must be set explicitly with -t. For a Verilog toplevel the
        # -timescale compile option handles this (and honors any finer per-module
        # directives), so -t is omitted there.
        if self.hdl_toplevel_lang == "vhdl" and self.timescale is not None:
            timescale_opts = ["-t", self.timescale[1]]
        else:
            timescale_opts = []

        gpi_if_entry = self.gpi_interfaces[0]
        if gpi_if_entry == "fli":
            lib_opts = [
                "-foreign",
                "cocotb_bootstrap_entry "
                + cocotb_tools.config.lib_entry("fli", "questa"),
            ]
        elif gpi_if_entry == "vhpi":
            lib_opts = [
                "-foreign",
                "cocotb_bootstrap_entry "
                + cocotb_tools.config.lib_entry("vhpi", "questa"),
            ]
        else:
            lib_opts = [
                "-pli",
                cocotb_tools.config.lib_entry("vpi", "questa"),
            ]

        cmds.append(
            [
                *self._get_sim_cmd_prefix(),
                "qrun",
                "-simulate",
                "-outdir",
                str(self.qrun_outdir),
                *verbosity_opts,
                *waves_opts,
                *(
                    ["-gui", "-visualizer", "-designfile", str(self.design_file)]
                    if self.gui
                    else ["-c"]
                ),
                "-onfinish",
                "stop" if self.gui else "exit",
                *lib_opts,
                *timescale_opts,
                *self.test_args,
                "-top",
                f"{self.hdl_toplevel_library}.{self.sim_hdl_toplevel}",
                *self.plusargs,
                *pre_cmd,
                "-do",
                do_script,
                *self._get_sim_cmd_suffix(),
            ]
        )

        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl(
            "questa", *self.gpi_interfaces
        )

        return cmds


class Ghdl(Runner):
    """Implementation of :class:`Runner` for GHDL.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
       * The mcode and LLVM JIT backends elaborate in :meth:`~Runner.test`, and use the
         ``build_args`` from :meth:`~Runner.build` again.
       * Pass simulation options such as ``--assert-level=error`` in ``test_args``.
         Pass other options such as ``--std=08`` in ``build_args`` or ``elab_args``.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {"vhdl": ["vpi"]}

    def _set_env_test(self) -> None:
        super()._set_env_test()
        if "COCOTB_TRUST_INERTIAL_WRITES" not in self.env:
            self.env["COCOTB_TRUST_INERTIAL_WRITES"] = "1"
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("ghdl", "vpi")

    def _simulator_in_path(self) -> None:
        if shutil.which("ghdl") is None:
            raise SystemExit("ERROR: ghdl executable not found!")

    def _is_jit_backend(self) -> bool:
        return "mcode" in self._version or "JIT" in self._version

    @cached_property
    def _version(self) -> str:
        result = subprocess.run(
            ["ghdl", "--version"],
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        return result.stdout

    def _executable(self, hdl_toplevel: str) -> Path:
        return self.build_dir / hdl_toplevel.rpartition(".")[2].lower()

    def _use_external_viewer(self) -> bool:
        return True

    def _waves_file(self) -> Path | None:
        if self._wave_file is not None:
            return self._wave_file
        return Path(f"{self.sim_hdl_toplevel}.ghw")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        raise RuntimeError

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        raise RuntimeError

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f"-g{name}={value}" for name, value in parameters.items()]

    def _build_command(self) -> list[_Command]:
        sources = self._sources + self._vhdl_sources

        for source in sources:
            if source.tag is not VHDL:
                raise ValueError(
                    f"{type(self).__qualname__} only supports VHDL. {str(source.value)!r} cannot be compiled."
                )

        for arg in self._build_args:
            if arg.tag not in (VHDL, None):
                raise ValueError(
                    f"{type(self).__qualname__} only supports VHDL. build_args {arg.value!r} will not be applied."
                )

        # JIT backends use the build_args again in the test_dir, so relative library
        # paths must not depend on the current directory.
        self.build_args = [
            f"-P{get_abs_path(Path(self.cwd) / arg[2:].removeprefix('='))}"
            if arg.startswith("-P")
            else arg
            for arg in self.build_args
        ]

        cmds = [
            ["ghdl", "-i"]
            + [f"--work={self.hdl_library}"]
            + [arg.value for arg in self._build_args]
            + [f"--workdir={self.build_dir}"]
            + [str(source.value) for source in sources]
        ]

        if self.hdl_toplevel is not None:
            # For JIT backends, -m analyzes the design units. test() passes
            # elab_args to -r, which elaborates and runs the design.
            elab_args = [] if self._is_jit_backend() else self.elab_args
            output = (
                []
                if self._is_jit_backend()
                else ["-o", str(self._executable(self.hdl_toplevel))]
            )
            cmds += [
                [
                    "ghdl",
                    "-m",
                    f"--work={self.hdl_library}",
                    *(arg.value for arg in self._build_args),
                    *elab_args,
                    f"--workdir={self.build_dir}",
                    f"-P{self.build_dir}",
                    *output,
                    self.hdl_toplevel,
                ]
            ]

        return cmds

    def _test_command(self) -> list[_Command]:
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for GHDL.")

        ghdl_run_args = self.build_args + self.elab_args

        if self._is_jit_backend() and self.timescale:
            # GHDL accepts --time-resolution before the top-level unit.
            _, precision = self.timescale
            if precision == "1fs":
                ghdl_time_resolution = "fs"
            elif precision == "1ps":
                ghdl_time_resolution = "ps"
            elif precision == "1ns":
                ghdl_time_resolution = "ns"
            elif precision == "1us":
                ghdl_time_resolution = "us"
            elif precision == "1ms":
                ghdl_time_resolution = "ms"
            elif precision == "1s":
                ghdl_time_resolution = "sec"
            else:
                raise ValueError(
                    "GHDL only supports the following precisions in timescale: 1fs, 1ps, 1us, 1ms, 1s"
                )

            ghdl_run_args.append(f"--time-resolution={ghdl_time_resolution}")

        if self._is_jit_backend():
            run_cmd = [
                "ghdl",
                "-r",
                f"--work={self.hdl_toplevel_library}",
                *ghdl_run_args,
                f"--workdir={self.build_dir}",
                f"-P{self.build_dir}",
                self.sim_hdl_toplevel,
            ]
        else:
            run_cmd = [str(self._executable(self.sim_hdl_toplevel))]

        cmds = [
            self._get_sim_cmd_prefix()
            + run_cmd
            + ["--vpi=" + cocotb_tools.config.lib_entry("vpi", "ghdl")]
            + self.test_args
            + self.plusargs
            + self._get_parameter_options(self.parameters)
            + ([f"--wave={self._waves_file()}"] if self.waves or self.gui else [])
            + self._get_sim_cmd_suffix(),
        ]

        return cmds


class Nvc(Runner):
    """Implementation of :class:`Runner` for NVC.

    .. admonition:: Simulator-specific Usage

       * Supports specifying a particular entity architecture by setting hdl_toplevel to {entity}-{arch}.
       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
       * Does not support the ``timescale`` argument to :meth:`~Runner.build` or :meth:`~Runner.test`.
       * Verilog sources must end in ``.v`` or ``.sv``, even when tagged with :class:`Verilog`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {
        "vhdl": ["vhpi"],
        "verilog": ["vhpi"],
    }

    _build_stacklevel: ClassVar[int] = 3

    def __init__(self) -> None:
        super().__init__()
        self.analysis_args: list[str] = []

        version_str = subprocess.run(
            ["nvc", "--version"],
            check=True,
            text=True,
            stdout=subprocess.PIPE,
        ).stdout
        version = NvcVersion.from_commandline(version_str)
        if version > NvcVersion("1.16"):
            self._preserve_case = ["--preserve-case"]
        else:
            self._preserve_case = []

    def build(
        self,
        hdl_library: str = "top",
        verilog_sources: Sequence[PathLike | Verilog] = [],
        vhdl_sources: Sequence[PathLike | VHDL] = [],
        sources: Sequence[PathLike | VHDL | Verilog | VerilatorControlFile] = [],
        includes: Sequence[PathLike] = [],
        defines: Mapping[str, object] = {},
        parameters: Mapping[str, object] = {},
        build_args: Sequence[str | VHDL | Verilog] = [],
        hdl_toplevel: str | None = None,
        always: bool = False,
        build_dir: PathLike | None = None,
        cwd: PathLike | None = None,
        clean: bool = False,
        verbose: bool = False,
        timescale: tuple[str, str] | None = None,
        waves: bool = False,
        wave_file: PathLike | None = None,
        log_file: PathLike | None = None,
        *,
        elab_args: Sequence[str] = (),
        analysis_args: Sequence[str] = (),
    ) -> None:
        """Build the HDL sources with NVC.

        See :meth:`Runner.build` for the common build arguments.
        NVC uses *build_args* for global options during both build and test.

        Args:
            analysis_args: NVC analysis options, such as ``--relaxed``.
                These options go after ``-a`` and before the source files.

                .. versionadded:: 2.2
        """
        __tracebackhide__ = True

        self.analysis_args = list(analysis_args)
        super().build(
            hdl_library=hdl_library,
            verilog_sources=verilog_sources,
            vhdl_sources=vhdl_sources,
            sources=sources,
            includes=includes,
            defines=defines,
            parameters=parameters,
            build_args=build_args,
            hdl_toplevel=hdl_toplevel,
            always=always,
            build_dir=build_dir,
            cwd=cwd,
            clean=clean,
            verbose=verbose,
            timescale=timescale,
            waves=waves,
            wave_file=wave_file,
            log_file=log_file,
            elab_args=elab_args,
        )

    def _set_env_test(self) -> None:
        super()._set_env_test()
        if "COCOTB_TRUST_INERTIAL_WRITES" not in self.env:
            self.env["COCOTB_TRUST_INERTIAL_WRITES"] = "1"
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("nvc", "vhpi")

    def _simulator_in_path(self) -> None:
        if shutil.which("nvc") is None:
            raise SystemExit("ERROR: nvc executable not found!")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"-I{include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"-D{name}={value}" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f"-g{name}={value}" for name, value in parameters.items()]

    def _use_external_viewer(self) -> bool:
        return True

    def _waves_file(self) -> Path | None:
        if self._wave_file is not None:
            return self._wave_file
        return Path(f"{self.sim_hdl_toplevel}.fst")

    def _build_command(self) -> list[_Command]:
        sources = self._sources + self._vhdl_sources + self._verilog_sources

        for source in sources:
            if source.tag not in (VHDL, Verilog):
                raise ValueError(
                    f"{type(self).__qualname__} only supports VHDL and Verilog. {str(source.value)!r} cannot be compiled."
                )

        for arg in self._build_args:
            if arg.tag not in (VHDL, None):
                raise ValueError(
                    f"{type(self).__qualname__} only supports VHDL build_args. {arg.value!r} will not be applied."
                )

        verilog_args: _Command = []
        if any(source.tag is Verilog for source in sources):
            verilog_args += self._get_include_options(self.includes)
            verilog_args += self._get_define_options(self.defines)

        cmds = [
            [
                "nvc",
                f"--work={self.hdl_library}",
                "-L",
                str(get_abs_path(self.build_dir)),
            ]
            + [arg.value for arg in self._build_args]
            + ["-a"]
            + self.analysis_args
            + [str(source.value) for source in sources]
            + verilog_args
            + self._preserve_case
        ]

        return cmds

    def _test_command(self) -> list[_Command]:
        work_library = str(get_abs_path(self.build_dir / self.hdl_toplevel_library))
        cmds = [
            [
                *self._get_sim_cmd_prefix(),
                "nvc",
                f"--work={self.hdl_toplevel_library}:{work_library}",
                "-L",
                str(get_abs_path(self.build_dir)),
            ]
            + [arg.value for arg in self._build_args]
            + ["-e", self.sim_hdl_toplevel, "--no-save", "--jit"]
            + self.elab_args
            + self._get_parameter_options(self.parameters)
            + ["-r"]
            + self.test_args
            + ["--load=" + cocotb_tools.config.lib_entry("vhpi", "nvc")]
            + self.plusargs
            + ([f"--wave={self._waves_file()}"] if self.waves or self.gui else [])
            + self._get_sim_cmd_suffix(),
        ]

        return cmds


class AldecBase(Runner):
    """Implementation of :class:`Runner` for Aldec VsimSA.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``timescale`` argument to :meth:`~Runner.build` or :meth:`~Runner.test`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {
        "verilog": ["vpi"],
        "vhdl": ["vhpi"],
    }

    def _simulator_in_path(self) -> None:
        if shutil.which("vsimsa") is None:
            raise SystemExit("ERROR: vsimsa executable not found!")

    def _set_env_build(self) -> None:
        super()._set_env_build()
        # Load the VPI implementation so it can register system functions.
        self.env["COCOTB_BOOTSTRAP"] = cocotb_tools.config.gpi_entry_point()
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("riviera", "vpi")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"+incdir+{_as_tcl_value(str(include))}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"'+define+{name}={value}'" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f"-g{name}={value}" for name, value in parameters.items()]

    def _build_command(self) -> list[_Command]:
        do_script: list[str] = ["onerror {\n quit -code 1 \n}"]

        out_file = self.build_dir / self.hdl_library / f"{self.hdl_library}.lib"

        sources = self._sources + self._vhdl_sources + self._verilog_sources

        if outdated(out_file, (source.value for source in sources)) or self.always:
            vhdl_args = [
                arg.value for arg in self._build_args if arg.tag in (VHDL, None)
            ]
            verilog_args = [
                arg.value for arg in self._build_args if arg.tag in (Verilog, None)
            ]
            defines = " ".join(self._get_define_options(self.defines))
            includes = " ".join(self._get_include_options(self.includes))
            verilog_args_str = " ".join(v for v in verilog_args)
            vhdl_args_str = " ".join(v for v in vhdl_args)
            hdl_library = _as_tcl_value(self.hdl_library)
            ext_name = _as_tcl_value(cocotb_tools.config.lib_entry("vpi", "riviera"))

            do_script.append(f"alib {hdl_library}")

            for source in sources:
                if source.tag is Verilog:
                    do_script.append(
                        f"alog -work {hdl_library} -pli {ext_name} -sv {defines} {includes} {verilog_args_str} {_as_tcl_value(str(source.value))}"
                    )
                elif source.tag is VHDL:
                    do_script.append(
                        f"acom -work {hdl_library} {vhdl_args_str} {_as_tcl_value(str(source.value))}"
                    )
                else:
                    raise ValueError(f"Unsupported file type: {source.value}")

        # Explicitly exit the script at the end. In batch mode, which is invoked
        # implicitly by redirecting STDOUT/STDERR of the alog/acom commands,
        # the tool exits by itself even without this 'exit' command -- but not
        # when running from an interactive terminal. Be explicit for predictable
        # behavior.
        do_script.append("exit")

        with tempfile.NamedTemporaryFile(delete=False) as do_file:
            do_file.write("\n".join(do_script).encode())

        return [["vsimsa", "-do", do_file.name]]

    def _test_command(self) -> list[_Command]:
        do_script: str = ""

        do_script = self._append_onerror_command(do_script)
        extra_args = " ".join(
            _as_tcl_value(arg)
            for arg in self.elab_args
            + self.test_args
            + self._get_parameter_options(self.parameters)
        )

        if self.hdl_toplevel_lang == "vhdl":
            do_script += "asim +access +w_nets -interceptcoutput -loadvhpi {EXT_NAME} {EXTRA_ARGS} {TOPLEVEL} {PLUSARGS}\n".format(
                TOPLEVEL=_as_tcl_value(
                    f"{self.hdl_toplevel_library}.{self.sim_hdl_toplevel}"
                ),
                EXT_NAME=_as_tcl_value(
                    cocotb_tools.config.lib_entry("vhpi", "riviera")
                ),
                EXTRA_ARGS=extra_args,
                PLUSARGS=" ".join(_as_tcl_value(v) for v in self.plusargs),
            )

            self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl(
                "riviera", "vhpi", "vpi"
            )
        else:
            do_script += "asim +access +w_nets -interceptcoutput -pli {EXT_NAME} {EXTRA_ARGS} {TOPLEVEL} {PLUSARGS} \n".format(
                TOPLEVEL=_as_tcl_value(
                    f"{self.hdl_toplevel_library}.{self.sim_hdl_toplevel}"
                ),
                EXT_NAME=_as_tcl_value(cocotb_tools.config.lib_entry("vpi", "riviera")),
                EXTRA_ARGS=extra_args,
                PLUSARGS=" ".join(_as_tcl_value(v) for v in self.plusargs),
            )

            self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl(
                "riviera", "vpi", "vhpi"
            )

        do_script = self._append_pre_cmd(do_script)

        if self.waves:
            do_script += "log -recursive /*;"

        do_script = self._append_run_commands(do_script)

        with tempfile.NamedTemporaryFile(delete=False) as do_file:
            do_file.write(do_script.encode())

        return self._simulator_command(do_file)

    def _append_onerror_command(self, do_script: str) -> str:
        return do_script + "\nonerror {\n quit -code 1 \n} \n"

    def _append_run_commands(self, do_script: str) -> str:
        """Append simulator-specific run commands."""
        return do_script + "run -all \nexit"

    def _simulator_command(self, do_file: Any) -> list[_Command]:
        """Return the simulator invocation command."""
        return [
            [
                *self._get_sim_cmd_prefix(),
                "vsimsa",
                "-do",
                do_file.name,
                *self._get_sim_cmd_suffix(),
            ]
        ]

    def _append_pre_cmd(self, do_script: str) -> str:
        """Hook for subclasses to extend do_script with simulator-specific pre_cmd."""
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for this simulator.")
        return do_script


class Riviera(AldecBase):
    """Implementation of :class:`Runner` for Aldec Riviera-Pro.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``timescale`` argument to :meth:`~Runner.build` or :meth:`~Runner.test`.
    """

    def _append_onerror_command(self, do_script: str) -> str:
        if self.gui:
            return do_script
        else:
            return super()._append_onerror_command(do_script)

    def _append_run_commands(self, do_script: str) -> str:
        if getattr(self, "gui", False):
            return do_script + "echo execute run -all to run the whole simulation."
        else:
            return do_script + "run -all \nexit"

    def _simulator_command(self, do_file: Any) -> list[_Command]:
        if getattr(self, "gui", False):
            return [
                [
                    *self._get_sim_cmd_prefix(),
                    "riviera",
                    "-do",
                    do_file.name,
                    *self._get_sim_cmd_suffix(),
                ]
            ]
        else:
            return [
                [
                    *self._get_sim_cmd_prefix(),
                    "vsimsa",
                    "-do",
                    do_file.name,
                    *self._get_sim_cmd_suffix(),
                ]
            ]

    def _append_pre_cmd(self, do_script: str) -> str:
        if self.pre_cmd is None:
            return do_script

        if not isinstance(self.pre_cmd, list):
            raise TypeError("pre_cmd must be a list of strings.")
        if not all(isinstance(s, str) for s in self.pre_cmd):
            raise TypeError("pre_cmd must be a list of strings.")

        for s in self.pre_cmd:
            do_script += f"{s}; "
        return do_script + "\n"


class ActiveHDL(AldecBase):
    """Implementation of :class:`Runner` for Aldec Active-HDL.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
       * Does not support the ``gui`` argument to :meth:`~Runner.test`.
       * Does not support the ``timescale`` argument to :meth:`~Runner.build` or :meth:`~Runner.test`.
    """

    def _append_pre_cmd(self, do_script: str) -> str:
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for Aldec ActiveHDL.")
        return do_script


class Verilator(Runner):
    """Implementation of :class:`Runner` for Verilator.

    .. admonition:: Simulator-specific Usage

       * ``waves=True`` *must* be given to :meth:`~Runner.build` if either ``waves`` or ``gui`` are to be used during :meth:`~Runner.test`.
       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {"verilog": ["vpi"]}

    def _set_env_test(self) -> None:
        super()._set_env_test()
        if "COCOTB_TRUST_INERTIAL_WRITES" not in self.env:
            self.env["COCOTB_TRUST_INERTIAL_WRITES"] = "1"
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("verilator", "vpi")

    def _simulator_in_path(self) -> None:
        # the verilator binary is only needed for building
        return

    def _use_external_viewer(self) -> bool:
        return True

    def _waves_file(self) -> Path | None:
        if self._wave_file is not None:
            return self._wave_file
        return Path("dump.vcd")

    def _trace_args(self) -> list[str]:
        if not self.waves:
            return []
        ext = self._wave_file.suffix.lower() if self._wave_file is not None else ".vcd"
        if ext == ".vcd":
            return ["--trace"]
        elif ext == ".fst":
            return ["--trace-fst"]
        elif ext == ".saif":
            return ["--trace-saif"]
        else:
            raise ValueError(
                f"Unsupported wave file extension '{ext}' for Verilator. "
                "Supported extensions: .vcd, .fst, .saif"
            )

    def _simulator_in_path_build_only(self) -> None:
        executable = shutil.which("verilator")
        if executable is None:
            raise SystemExit("ERROR: verilator executable not found!")
        self.executable: str = executable

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"-I{include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"-D{name}={value}" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f"-G{name}={value}" for name, value in parameters.items()]

    def _build_command(self) -> list[_Command]:
        self._simulator_in_path_build_only()

        sources = self._sources + self._verilog_sources

        for source in sources:
            if source.tag not in (Verilog, VerilatorControlFile):
                raise ValueError(
                    f"{type(self).__qualname__} only supports Verilog and Verilator Control Files. {str(source.value)!r} cannot be compiled."
                )

        for arg in self._build_args:
            if arg.tag not in (Verilog, None):
                raise ValueError(
                    f"{type(self).__qualname__} only supports Verilog. build_args {arg.value!r} will not be applied."
                )

        if self.hdl_toplevel is None:
            raise ValueError(
                f"{type(self).__qualname__} requires the hdl_toplevel parameter to be specified."
            )

        # TODO: set "--debug" if self.verbose
        # TODO: support "--always"

        verilator_cpp = str(
            cocotb_tools.config.share_dir / "lib" / "verilator" / "verilator.cpp"
        )

        cmds = []
        cmds.append(
            [
                self.executable,
                "-cc",
                "--exe",
                "-Mdir",
                str(self.build_dir),
                "--top-module",
                self.hdl_toplevel,
                "--vpi",
                "--public-flat-rw",
                "--prefix",
                "Vtop",
                "-o",
                self.hdl_toplevel,
                "-LDFLAGS",
                f"-Wl,-rpath,{cocotb_tools.config.libs_dir} -L{cocotb_tools.config.libs_dir} -lcocotb_bootstrap -rdynamic",
            ]
            + self._trace_args()
            + [arg.value for arg in self._build_args]
            + self.elab_args
            + (
                ["--timescale", "{}/{}".format(*self.timescale)]
                if self.timescale is not None
                else []
            )
            + self._get_define_options(self.defines)
            + self._get_include_options(self.includes)
            + self._get_parameter_options(self.parameters)
            + [verilator_cpp]
            + [str(source.value) for source in sources]
        )

        cmds.append(
            [
                "make",
                "-j",
                f"{_get_max_parallel_build_jobs()}",
                "-C",
                str(self.build_dir),
                "-f",
                "Vtop.mk",
                f"VM_TRACE={int(self.waves)}",
            ]
        )

        return cmds

    def _test_command(self) -> list[_Command]:
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for Verilator.")

        out_file = self.build_dir / self.sim_hdl_toplevel
        return [
            self._get_sim_cmd_prefix()
            + [str(out_file)]
            + (
                ["--trace"]
                + (
                    ["--trace-file", str(self._wave_file)]
                    if self._wave_file is not None
                    else []
                )
                if self.waves or self.gui
                else []
            )
            + self.test_args
            + self.plusargs
            + self._get_sim_cmd_suffix(),
        ]


class Xcelium(Runner):
    """Implementation of :class:`Runner` for Cadence Xcelium.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``waves`` argument to :meth:`~Runner.build` (must be set in :meth:`~Runner.test` instead).
       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
       * Does not support the ``timescale`` argument to :meth:`~Runner.test`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {
        "verilog": ["vpi"],
        "vhdl": ["vhpi"],
    }

    def _simulator_in_path(self) -> None:
        if shutil.which("xrun") is None:
            raise SystemExit("ERROR: xrun executable not found!")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"-incdir {include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [
            f"-define {name}={_sv_escape_string(format(value))}"
            for name, value in defines.items()
        ]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f'-gpg "{name} => {value}"' for name, value in parameters.items()]

    def _build_command(self) -> list[_Command]:
        self.env["CDS_AUTO_64BIT"] = "all"

        if self.waves:
            raise RuntimeError(
                "waves is not supported in the build step. Please set it in the test step."
            )

        if self.hdl_toplevel is None:
            raise ValueError("A HDL toplevel is required in all Xcelium compiles.")

        verbosity_opts = []
        if self.verbose:
            verbosity_opts += ["-messages"]
            verbosity_opts += ["-status"]
            verbosity_opts += ["-gverbose"]  # print assigned generics/parameters

        else:
            verbosity_opts += ["-quiet"]

        sources = self._sources + self._vhdl_sources + self._verilog_sources

        for source in sources:
            if source.tag not in (VHDL, Verilog):
                raise ValueError(f"Unsupported file type: {source.value}")

        vhpi_opts = []
        if any(source.tag is VHDL for source in sources):
            # Xcelium 23.09.004 fixes cocotb issue #1076 as long as the
            # following define is set.
            vhpi_opts.append("-NEW_VHPI_PROPAGATE_DELAY")

        cmds = [
            ["xrun"]
            + ["-logfile"]
            + ["xrun_build.log"]
            + ["-elaborate"]
            + ["-xmlibdirname"]
            + [f"{self.build_dir}/xrun_snapshot"]
            + ["-licqueue"]
            + (["-clean"] if self.always else [])
            + verbosity_opts
            + ["-access +rwc"]
            + vhpi_opts
            + [f"-work {self.hdl_library}"]
            + (
                ["-timescale", "{}/{}".format(*self.timescale)]
                if self.timescale is not None
                else []
            )
            + [arg.value for arg in self._build_args]
            + self.elab_args
            + self._get_include_options(self.includes)
            + self._get_define_options(self.defines)
            + self._get_parameter_options(self.parameters)
            + [f"-top {self.hdl_toplevel}"]
            + [str(source_file.value) for source_file in sources]
        ]

        return cmds

    def _test_command(self) -> list[_Command]:
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for Xcelium.")

        if self.timescale is not None:
            raise RuntimeError(
                "timescale is not supported in the test step. Please set it in the build step."
            )

        self.env["CDS_AUTO_64BIT"] = "all"

        verbosity_opts = []
        if self.verbose:
            verbosity_opts += ["-messages"]
            verbosity_opts += ["-status"]
            verbosity_opts += ["-gverbose"]  # print assigned generics/parameters
            verbosity_opts += ["-pliverbose"]
            verbosity_opts += ["-plidebug"]  # Enhance the profile output with PLI info
            verbosity_opts += [
                "-plierr_verbose"
            ]  # Expand handle info in PLI/VPI/VHPI messages

        else:
            verbosity_opts += ["-quiet"]
            verbosity_opts += ["-plinowarn"]

        tmpdir = f"implicit_tmpdir_{self.current_test_name}"

        if self.hdl_toplevel_lang == "vhdl":
            xrun_top = ":"
        else:
            xrun_top = self.sim_hdl_toplevel

        if self.waves:
            input_tcl = [
                '-input "@database -open cocotb_waves -default" ',
                f'-input "@probe -database cocotb_waves -create {xrun_top} -all -depth all" ',
                '-input "@run" ',
                '-input "@exit" ',
            ]
        else:
            input_tcl = ["-input", "@run; exit;"]

        sources = self._sources + self._vhdl_sources + self._verilog_sources

        vhpi_opts = []
        if any(source.tag is VHDL for source in sources):
            # Xcelium 23.09.004 fixes cocotb issue #1076 as long as the
            # following define is set.
            vhpi_opts.append("-NEW_VHPI_PROPAGATE_DELAY")

        cmds = [["mkdir", "-p", tmpdir]]
        cmds += [
            [
                *self._get_sim_cmd_prefix(),
                "xrun",
                "-logfile",
                f"xrun_{self.current_test_name}.log",
                "-xmlibdirname",
                f"{self.build_dir}/xrun_snapshot",
                # + ["-vpicompat 1800v2005"]  # <1364v1995|1364v2001|1364v2005|1800v2005> Specify the IEEE VPI
                "-loadvpisim",
                cocotb_tools.config.lib_entry("vpi", "xcelium"),
                "-cds_implicit_tmpdir",
                tmpdir,
                "-licqueue",
                *vhpi_opts,
                *verbosity_opts,
                "-R",
                *self.test_args,
                *self.plusargs,
                "-gui" if self.gui else "",
                *input_tcl,
                *self._get_sim_cmd_suffix(),
            ]
        ]
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("xcelium", "vpi", "vhpi")

        return cmds


class Vcs(Runner):
    """Implementation of :class:`Runner` for Synopsys VCS.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
       * Does not support VHDL.
       * Does not support the ``timescale`` argument to :meth:`~Runner.build` or :meth:`~Runner.test`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {"verilog": ["vpi"]}

    def _simulator_in_path(self) -> None:
        if shutil.which("vcs") is None:
            raise SystemExit("ERROR: vcs executable not found!")

    def _set_env_build(self) -> None:
        super()._set_env_build()
        # Load the VPI implementation so it can register system functions.
        self.env["COCOTB_BOOTSTRAP"] = cocotb_tools.config.gpi_entry_point()
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("vcs", "vpi")

    def _set_env_test(self) -> None:
        super()._set_env_test()
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("vcs", "vpi")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"+incdir+{include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"+define+{name}={value}" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        if self.hdl_toplevel is None:
            raise ValueError("A HDL toplevel is required in all VCS compiles.")
        return [
            f"-pvalue+{self.hdl_toplevel}.{name}={value}"
            for name, value in parameters.items()
        ]

    @property
    def sim_file(self) -> Path:
        return self.build_dir / "simv"

    @property
    def _build_opts(self) -> list[str]:
        opts = [
            "-full64",
            "-debug_access+all",
            "+acc+3",
            "-sverilog",
            "-LDFLAGS -Wl,--no-as-needed",
        ]

        if self.verbose:
            opts += ["-diag all"]
        else:
            opts += ["-q"]
            opts += ["-suppress=VPI-CT-NS"]

        return opts

    def _build_command(self) -> list[_Command]:
        cmds: list[_Command] = []
        sources = self._sources + self._vhdl_sources + self._verilog_sources

        for source in sources:
            if source.tag not in (VHDL, Verilog):
                raise ValueError(f"Unsupported file type: {source.value}")

        if outdated(self.sim_file, (source.value for source in sources)) or self.always:
            cmds = [
                ["vcs"]
                + self._build_opts
                + ["-load", cocotb_tools.config.lib_entry("vpi", "vcs")]
                + [arg.value for arg in self._build_args]
                + self.elab_args
                + self._get_include_options(self.includes)
                + self._get_define_options(self.defines)
                + self._get_parameter_options(self.parameters)
                + ["-top", f"{self.hdl_toplevel}"]
                + [str(source.value) for source in sources]
                + ["-o", str(self.sim_file)]
            ]
        else:
            self.log.warning("Skipping compilation of %s", self.sim_file)

        return cmds

    def _test_command(self) -> list[_Command]:
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for Vcs.")

        verbosity_opts = []
        if self.verbose:
            verbosity_opts += ["-diag all"]
        else:
            verbosity_opts += ["-suppress=ASLR_DETECTED_INFO"]

        cmds = [
            [
                *self._get_sim_cmd_prefix(),
                str(self.sim_file),
                *verbosity_opts,
                *self.test_args,
                *self.plusargs,
                *self._get_sim_cmd_suffix(),
            ]
        ]

        return cmds


class Dsim(Runner):
    """Implementation of :class:`Runner` for Siemens DSim.

    .. admonition:: Simulator-specific Usage

       * Does not support the ``pre_cmd`` argument to :meth:`~Runner.test`.
    """

    supported_gpi_interfaces: ClassVar[dict[str, list[str]]] = {"verilog": ["vpi"]}

    def _simulator_in_path(self) -> None:
        if shutil.which("dsim") is None:
            raise SystemExit("ERROR: dsim executable not found!")

    def _set_env_test(self) -> None:
        super()._set_env_test()
        self.env["GPI_IMPL"] = cocotb_tools.config.gpi_impl("dsim", "vpi")

    def _get_include_options(self, includes: Sequence[PathLike]) -> _Command:
        return [f"+incdir+{include}" for include in includes]

    def _get_define_options(self, defines: Mapping[str, object]) -> _Command:
        return [f"+define+{name}={value}" for name, value in defines.items()]

    def _get_parameter_options(self, parameters: Mapping[str, object]) -> _Command:
        return [f"-defparam {name}={value}" for name, value in parameters.items()]

    @property
    def sim_file(self) -> Path:
        return self.build_dir / "image.so"

    def _use_external_viewer(self) -> bool:
        return True

    def _waves_file(self) -> Path | None:
        if self._wave_file is not None:
            return self._wave_file
        return Path("file.vcd")

    def _test_command(self) -> list[_Command]:
        if self.pre_cmd is not None:
            raise RuntimeError("pre_cmd is not implemented for DSim.")

        plusargs = self.plusargs
        if self.waves or self.gui:
            plusargs += [f"-waves {self._waves_file()}"]

        if self.timescale:
            plusargs += ["-timescale {}/{}".format(*self.timescale)]

        return [
            [
                "dsim",
                "-work",
                str(self.build_dir),
                "-pli_lib",
                cocotb_tools.config.lib_entry("vpi", "dsim"),
                "+acc+rwcbfsWF",
                "-image",
                "image",
                *self.test_args,
                *plusargs,
            ]
        ]

    def _build_command(self) -> list[_Command]:
        sources = self._sources + self._verilog_sources

        for source in sources:
            if source.tag is not Verilog:
                raise ValueError(
                    f"{type(self).__qualname__} only supports Verilog. {str(source.value)!r} cannot be compiled."
                )

        for arg in self._build_args:
            if arg.tag not in (Verilog, None):
                raise ValueError(
                    f"{type(self).__qualname__} only supports Verilog. build_args {arg!r} cannot be applied."
                )

        cmds: list[_Command] = []
        if outdated(self.sim_file, (source.value for source in sources)) or self.always:
            cmds = [
                [
                    *self._get_sim_cmd_prefix(),
                    "dsim",
                    "-work",
                    str(self.build_dir),
                    "-pli_lib",
                    cocotb_tools.config.lib_entry("vpi", "dsim"),
                    "+acc+rwcbfsWF",
                    "-genimage",
                    "image",
                ]
                + self._get_define_options(self.defines)
                + self._get_include_options(self.includes)
                + self._get_parameter_options(self.parameters)
                + [arg.value for arg in self._build_args]
                + self.elab_args
                + [str(source_file.value) for source_file in sources]
                + self._get_sim_cmd_suffix(),
            ]

        else:
            self.log.warning("Skipping compilation of %s", self.sim_file)

        return cmds


SUPPORTED_RUNNERS: dict[str, type[Runner]] = {
    "icarus": Icarus,
    "questa": Questa,
    "questa-qisqrun": QuestaQIS,
    "ghdl": Ghdl,
    "riviera": Riviera,
    "activehdl": ActiveHDL,
    "verilator": Verilator,
    "xcelium": Xcelium,
    "nvc": Nvc,
    "vcs": Vcs,
    "dsim": Dsim,
}
"""
Dictionary mapping of simulator names to corresponding Python runners.
The keys of this dictionary make up valid ``simulator_name`` strings to pass to :func:`get_runner()`.

External libraries may register additional implementations of Python runners
by adding keys to this dictionary.
"""


def get_runner(simulator_name: str) -> Runner:
    """Return an instance of a runner for *simulator_name*.

    Args:
        simulator_name: Name of simulator to get runner for.

    Raises:
        ValueError: If *simulator_name* is not one of the supported simulators or an alias of one.
    """

    try:
        return SUPPORTED_RUNNERS[simulator_name]()
    except KeyError:
        raise ValueError(
            f"Simulator {simulator_name!r} is not in supported list: {', '.join(SUPPORTED_RUNNERS)}"
        ) from None
