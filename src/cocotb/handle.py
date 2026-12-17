# Copyright cocotb contributors
# Copyright (c) 2013 Potential Ventures Ltd
# Copyright (c) 2013 SolarFlare Communications Inc
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import enum
import logging
import re
import warnings
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Sequence
from functools import cache, cached_property
from logging import Logger
from typing import (
    Any,
    Callable,
    Generic,
    NoReturn,
    TypeVar,
    Union,
    cast,
)

import cocotb.simulator
import cocotb_previews
from cocotb._base_triggers import TriggerCallback
from cocotb._deprecation import deprecated
from cocotb._gpi_triggers import (
    Edge,
    FallingEdge,
    ReadOnly,
    ReadWrite,
    RisingEdge,
    ValueChange,
    current_gpi_trigger,
)
from cocotb._utils import DocIntEnum
from cocotb.types import Array, Logic, LogicArray, Range, _resolve
from cocotb.types._logic_array import _str_literals
from cocotb_tools import _env

__all__ = (
    "ArrayObject",
    "Deposit",
    "EnumObject",
    "Force",
    "Freeze",
    "GPIDiscovery",
    "HierarchyArrayObject",
    "HierarchyObject",
    "Immediate",
    "IntegerObject",
    "LogicArrayObject",
    "LogicObject",
    "PackedArrayObject",
    "PackedObject",
    "PackedStructObject",
    "PackedUnionObject",
    "RealObject",
    "Release",
    "SimHandleBase",
    "StringObject",
    "ValueObjectBase",
)


@cache
def _int_bounds(width: int, signed: bool | None) -> tuple[int, int]:
    if signed is None:
        # We don't know if it's signed or unsigned, so return the full range.
        return -(1 << (width - 1)), (1 << width) - 1
    elif signed:
        return -(1 << (width - 1)), (1 << (width - 1)) - 1
    else:
        return 0, (1 << width) - 1


class SimHandleBase(ABC):
    """Base class for all simulation objects.

    All simulation objects are hashable and equatable by identity.

    .. code-block:: python

        a = dut.clk
        b = dut.clk
        assert a == b

    .. versionchanged:: 2.0
        ``get_definition_name()`` and ``get_definition_file()`` were removed in favor of :meth:`_def_name` and :meth:`_def_file`, respectively.
    """

    @abstractmethod
    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        self._handle = handle
        self._path: str = self._name if path is None else path
        """The path to this handle, or its name if this is the root handle.

        :meta public:
        """

    @property
    def _name(self) -> str:
        """The name of an object.

        :meta public:
        """
        return self._handle.get_name_string()

    @property
    def _type(self) -> str:
        """The type of an object as a string.

        :meta public:
        """
        return self._handle.get_type_string()

    @cached_property
    def _log(self) -> Logger:
        return logging.getLogger(f"cocotb.{self._name}")

    @property
    def _def_name(self) -> str:
        """The name of a GPI object's definition.

        This is the value of ``vpiDefName`` for VPI, ``vhpiNameP`` for VHPI,
        and ``mti_GetPrimaryName`` for FLI.
        Support for this depends on the specific object type and simulator used.

        :meta public:
        """
        return self._handle.get_definition_name()

    @property
    def _def_file(self) -> str:
        """The name of the file that sources the object's definition.

        This is the value of ``vpiDefFile`` for VPI, ``vhpiFileNameP`` for VHPI,
        and ``mti_GetRegionSourceName`` for FLI.
        Support for this depends on the specific object type and simulator used.

        :meta public:
        """
        return self._handle.get_definition_file()

    def __hash__(self) -> int:
        return hash(self._handle)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SimHandleBase):
            return NotImplemented
        return self._handle == other._handle

    def __repr__(self) -> str:
        desc = self._path
        defname = self._def_name
        if defname:
            desc += " with definition " + defname
            deffile = self._def_file
            if deffile:
                desc += " (at " + deffile + ")"
        return type(self).__qualname__ + "(" + desc + ")"

    def __bool__(self) -> NoReturn:
        raise TypeError(
            "This object cannot be cast to bool or used in conditionals. Use `obj is not None` check in conditionals."
        )

    def __getstate__(self) -> NoReturn:
        raise NotImplementedError("Cannot pickle simulator objects")


class _RangeableObjectMixin(SimHandleBase):
    """Base class for simulation objects that have a range."""

    @cached_property
    def range(self) -> Range:
        """Return a :class:`~cocotb.types.Range` over the indexes of the array/vector."""
        left, right, direction = self._handle.get_range()
        if direction == cocotb.simulator.RANGE_NO_DIR:
            raise RuntimeError("Expected range to have a direction but got none!")
        return Range(
            left, "to" if direction == cocotb.simulator.RANGE_UP else "downto", right
        )

    @property
    def left(self) -> int:
        """Return the leftmost index in the array/vector."""
        return self.range.left

    @property
    def direction(self) -> str:
        """Return the direction (``"to"``/``"downto"``) of indexes in the array/vector."""
        return self.range.direction

    @property
    def right(self) -> int:
        """Return the rightmost index in the array/vector."""
        return self.range.right

    def __len__(self) -> int:
        return len(self.range)


#: Type of keys (name or index) in HierarchyObjectBase.
KeyType = TypeVar("KeyType")

#: Subtype of :class:`SimHandleBase` returned when iterating or indexing a :class:`HierarchyArrayObject`.
HierarchyChildObjectT = TypeVar("HierarchyChildObjectT", bound=SimHandleBase)


class GPIDiscovery(DocIntEnum):
    """Simulator object discovery strategy."""

    AUTO = (0, "Automatic discovery using all registered interfaces.")
    NATIVE = (1, "Native discovery using only the parent's native interface.")


class _HierarchyObjectBase(SimHandleBase, Generic[KeyType]):
    """Base class for hierarchical simulation objects.

    Hierarchical objects don't have values, they are just scopes/namespaces of other objects.
    This includes array-like hierarchical structures like "generate loops"
    and named hierarchical structures like "generate blocks" or "module"/"entity" instantiations.

    This base class defines logic to discover, cache, and inspect child objects.
    It provides a :class:`dict`-like interface for doing so.

    :meth:`_keys`, :meth:`_values`, and :meth:`_items` mimic their :class:`dict` counterparts.
    You can also iterate over an object, which returns child objects, not keys like in :class:`dict`;
    and can check the :func:`len`.

    See :class:`HierarchyObject` and :class:`HierarchyArrayObject` for examples.
    """

    @abstractmethod
    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)
        self._sub_handles: dict[KeyType, SimHandleBase] = {}
        self._discovered = False

    def _keys(self) -> Iterable[KeyType]:
        """Iterate over the keys (name or index) of the child objects.

        :meta public:
        """
        self._discover_all()
        return self._sub_handles.keys()

    def _values(self) -> Iterable[SimHandleBase]:
        """Iterate over the child objects.

        :meta public:
        """
        self._discover_all()
        return self._sub_handles.values()

    def _items(self) -> Iterable[tuple[KeyType, SimHandleBase]]:
        """Iterate over ``(key, object)`` tuples of child objects.

        :meta public:
        """
        self._discover_all()
        return self._sub_handles.items()

    def _discover_all(self) -> None:
        """When iterating or performing IPython tab completion, we run through ahead of
        time and discover all possible children, populating the :any:`_sub_handles`
        mapping. Hierarchy can't change after elaboration so we only have to
        do this once.
        """
        if self._discovered:
            return

        for thing in self._handle.iterate(cocotb.simulator.OBJECTS):
            name = thing.get_name_string()

            # translate HDL name into a consistent key name
            try:
                key = self._sub_handle_key(name)
            except ValueError:
                self._log.exception(
                    "Unable to translate handle >%s< to a valid _sub_handle key",
                    name,
                )
                continue

            # compute a full path using the key name
            path = self._child_path(key)

            # attempt to create the child object
            try:
                hdl = _make_sim_object(thing, path)
            except NotImplementedError:
                self._log.exception(
                    "Unable to construct a SimHandle object for %s", path
                )
                continue

            # add to cache
            self._sub_handles[key] = hdl

        self._discovered = True

    def _get(
        self, key: KeyType, discovery_method: GPIDiscovery = GPIDiscovery.AUTO
    ) -> SimHandleBase | None:
        """Query the simulator for an object with the specified *key*.

        Like Python's native dictionary ``get``-function, this returns ``None`` if the object
        is not found instead of raising an :exc:`AttributeError`.

        Generally, use the ``handle[child_name]`` syntax instead, unless you have to change the
        *discovery_method* or want to check for optional signals.

        :meta public:

        Args:
            key: The child object by name.
            discovery_method: Optional selection of discovery strategy. :data:`~cocotb.handle.GPIDiscovery.AUTO` by default.

        Returns:
            The child object, or ``None`` if not found.
        """
        # try to use cached value
        try:
            return self._sub_handles[key]
        except KeyError:
            pass

        # try to get value from GPI
        new_handle = self._get_handle_by_key(key, discovery_method)
        if new_handle is None:
            return None

        # if successful, construct and cache
        sub_handle = _make_sim_object(new_handle, self._child_path(key))
        self._sub_handles[key] = sub_handle

        return sub_handle

    @abstractmethod
    def _get_handle_by_key(
        self, key: KeyType, discovery_method: GPIDiscovery
    ) -> cocotb.simulator.sim_obj | None:
        """Get child object by key from the simulator.

        Args:
            key: The key of the child object.
            discovery_method: How to discover the object using the GPI.

        Returns:
            A raw simulator handle for the child object at the given key, or ``None``.
        """

    @abstractmethod
    def _child_path(self, key: KeyType) -> str:
        """Compute the path string of a child object at the given key.

        Args:
            key: The key of the child object.

        Returns:
            A path string of the child object at the a given key.
        """

    @abstractmethod
    def _sub_handle_key(self, name: str) -> KeyType:
        """Translate a discovered child object name into a key.

        Args:
            name: The child's name in this parent, before resolving references.

        Returns:
            A unique key for the child object.

        Raises:
            ValueError: if unable to translate handle to a valid _sub_handle key.
        """

    def __iter__(self) -> Iterator[SimHandleBase]:
        return iter(self._values())

    @deprecated("`len(handle)` on non-array-like objects is deprecated.")
    def __len__(self) -> int:
        self._discover_all()
        return len(self._sub_handles)

    def __dir__(self) -> Iterable[str]:
        """Permits IPython tab completion and debuggers to work."""
        self._discover_all()
        return set(super().__dir__()) | {str(k) for k in self._keys()}


class HierarchyObject(_HierarchyObjectBase[str]):
    r"""A simulation object that is a name-indexed collection of hierarchical simulation objects.

    Inherits from :class:`SimHandleBase`.

    This class is used for named hierarchical structures, such as "generate blocks" or "module"/"entity" instantiations.

    Children under this structure are found by using the name of the child with either the attribute syntax or index syntax.
    For example, if in your :envvar:`COCOTB_TOPLEVEL` entity/module you have a signal/net named ``count``, you could do either of the following.

    .. code-block:: python

        dut.count  # attribute syntax
        dut["count"]  # index syntax

    Attribute syntax is usually shorter and easier to read, and is more common.
    However, it has limitations:

    - the name cannot start with a number
    - the name cannot start with a ``_`` character
    - the name can only contain ASCII letters, numbers, and the ``_`` character.

    Any possible name of an object is supported with the index syntax,
    but it can be more verbose.

    Accessing a non-existent child with attribute syntax results in an :class:`AttributeError`,
    and accessing a non-existent child with index syntax results in a :class:`KeyError`.

    .. note::
        If you need to access signals/nets that start with ``_``,
        or use escaped identifier (Verilog) or extended identifier (VHDL) characters,
        you have to use the index syntax.
        Accessing escaped/extended identifiers requires enclosing the name
        with leading and trailing double backslashes (``\\``).

        .. code-block:: python

            dut["_underscore_signal"]
            dut["\\%extended !ID\\"]

    Iteration yields all child objects in no particular order.
    The :func:`len` function can be used to find the number of children.

    .. code-block:: python

        # discover all children in 'some_module'
        total = 0
        for handle in dut.some_module:
            cocotb.log("Found %r", handle._path)
            total += 1

        # make sure we found them all
        assert len(dut.some_module) == total
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def __setattr__(self, name: str, value: object) -> None:
        # private attributes pass through directly
        if name.startswith("_"):
            return object.__setattr__(self, name, value)

        try:
            getattr(self, name)
        except AttributeError:
            raise AttributeError(
                f"Cannot set attribute {name!r} on simulation object {self._path}. No such object exists."
            ) from None
        else:
            raise AttributeError(
                f"Cannot set attribute {name!r} on simulation object {self._path}. Did you forget to add `.value`?"
            )

    def __getattr__(self, name: str) -> SimHandleBase:
        if name.startswith("_"):
            return object.__getattribute__(self, name)

        handle = self._get(name)
        if handle is None:
            raise AttributeError(f"{self._path} contains no child object named {name}")
        return handle

    def __getitem__(self, key: str) -> SimHandleBase:
        handle = self._get(key)
        if handle is None:
            raise KeyError(f"{self._path} contains no child object named {key}")
        return handle

    @deprecated(
        "Use `handle[child_name]` syntax instead. If extended identifiers are needed simply add a '\\' character before and after the name."
    )
    def _id(self, name: str, extended: bool = True) -> SimHandleBase:
        """Query the simulator for an object with the specified *name*.

        If *extended* is ``True``, run the query only for VHDL extended identifiers.
        For Verilog, only ``extended=False`` is supported.

        :meta public:

        Args:
            name: The child object by name.
            extended: If ``True``, treat the *name* as an extended identifier.

        Returns:
            The child object.

        Raises:
            AttributeError: If the child object is not found.

        .. deprecated:: 2.0
            Use ``handle[child_name]`` syntax instead.
            If extended identifiers are needed simply add a ``\\`` character before and after the name.

        """
        if extended:
            name = "\\" + name + "\\"

        handle = self._get(name)
        if handle is None:
            raise AttributeError(f"{self._path} contains no child object named {name}")
        return handle

    def _child_path(self, key: str) -> str:
        delimiter = "::" if self._type == "GPI_PACKAGE" else "."
        return f"{self._path}{delimiter}{key}"

    def _sub_handle_key(self, name: str) -> str:
        return name

    def _get_handle_by_key(
        self, key: str, discovery_method: GPIDiscovery
    ) -> cocotb.simulator.sim_obj | None:
        return self._handle.get_handle_by_name(key, discovery_method)


class HierarchyArrayObject(
    _HierarchyObjectBase[int], _RangeableObjectMixin, Generic[HierarchyChildObjectT]
):
    """A simulation object that is an array of hierarchical simulation objects.

    Inherits from :class:`SimHandleBase`.

    This class is used for array-like hierarchical structures like "generate loops".

    Children of this object are found by supplying a numerical index using index syntax.
    For example, if you have a design with a generate loop ``gen_pipe_stages`` from the range ``0`` to ``7``:

    .. code-block:: python

        block_0 = dut.gen_pipe_stages[0]
        block_7 = dut.gen_pipe_stages[7]

    Accessing a non-existent child results in an :class:`IndexError`.

    Iteration yields all child objects in order.

    .. code-block:: python

        # set all 'reg's in each pipe stage to 0
        for pipe_stage in dut.gen_pipe_stages:
            pipe_stage.reg.value = 0

    Use the :meth:`range` property if you want to iterate over the indexes.
    The :func:`len` function can be used to find the number of elements.

    .. code-block:: python

        # set all 'reg's in each pipe stage to 0
        for idx in dut.gen_pipe_stages.range:
            dut.gen_pipe_stages[idx].reg.value = 0

        # make sure we have all the pipe stages
        assert len(dut.gen_pipe_stage) == len(dut.gen_pipe_stages.range)
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def _sub_handle_key(self, name: str) -> int:
        # This is slightly hacky, but we need to extract the index from the name
        # See also GEN_IDX_SEP_* in VhpiImpl.h for the VHPI separators.
        #
        # FLI and VHPI:       _name(X) where X is the index
        # VHPI(ALDEC):        _name__X where X is the index
        # VPI:                _name[X] where X is the index
        result = re.match(rf"{re.escape(self._name)}__(?P<index>-?\d+)$", name)
        if not result:
            result = re.match(
                rf"{re.escape(self._name)}\((?P<index>-?\d+)\)$", name, re.IGNORECASE
            )
        if not result:
            result = re.match(rf"{re.escape(self._name)}\[(?P<index>-?\d+)\]$", name)

        if result:
            return int(result.group("index"))
        else:
            raise ValueError(f"Unable to match an index pattern: {name}")

    def _child_path(self, key: int) -> str:
        return f"{self._path}[{key}]"

    def _get_handle_by_key(
        self, key: int, discovery_method: GPIDiscovery
    ) -> cocotb.simulator.sim_obj | None:
        if discovery_method is not GPIDiscovery.AUTO:
            raise NotImplementedError(
                f"Only GPIDiscovery.AUTO is supported for {type(self).__qualname__} right now"
            )
        return self._handle.get_handle_by_index(key)

    def __getitem__(self, key: int) -> HierarchyChildObjectT:
        if isinstance(key, slice):
            raise TypeError("Slice indexing is not supported")

        handle = self._get(key)
        if handle is None:
            raise IndexError(f"{self._path} contains no child object at index {key}")
        return cast("HierarchyChildObjectT", handle)

    # ideally `__len__` could be implemented in terms of `range`, but `range` doesn't work universally.

    def __iter__(self) -> Iterator[HierarchyChildObjectT]:
        self._discover_all()
        sub_handles = cast("dict[int, HierarchyChildObjectT]", self._sub_handles)
        # Must sort discovered indexes because `range` doesn't work universally.
        for i in sorted(sub_handles):
            yield sub_handles[i]

    def __len__(self) -> int:
        self._discover_all()
        return len(self._sub_handles)


class _GPISetAction(enum.Enum):
    # TODO make this a PyGPI exposed Enum
    DEPOSIT = 0
    FORCE = 1
    RELEASE = 2
    NO_DELAY = 3
    OLD_IMMEDIATE = 0


_ValueT = TypeVar("_ValueT")


class _Action(Generic[_ValueT]):
    @abstractmethod
    def _dispatch(self, obj: ValueObjectBase[Any, _ValueT]) -> None: ...


class Deposit(_Action[_ValueT]):
    r""":term:`Inertially deposit <inertial deposit>` the given value on a simulator object.

    If another :term:`deposit` comes after this deposit, the newer deposit overwrites the old value.
    If an HDL process is :term:`driving` the signal/net/register where a deposit from cocotb is made,
    the deposited value will be overwritten at the end of the next delta cycle,
    essentially causing a single delta cycle "glitch" in the waveform.

    .. note::
        VHDL applies writes according to their definition.
        ``signal`` writes are set inertially, regardless of using this class;
        while ``variable`` writes are set immediately, regardless of using this class.
    """

    def __init__(self, value: _ValueT) -> None:
        self.value = value

    def _dispatch(self, obj: ValueObjectBase[Any, _ValueT]) -> None:
        return obj._set_value(self.value, _GPISetAction.DEPOSIT)


class Force(_Action[_ValueT]):
    r""":term:`Force <force>` the given value on a simulator object immediately.

    Further :term:`deposits <deposit>` from cocotb or :term:`drives <driving>` from HDL processes
    do not cause the value to change until the handle is :term:`released <release>` by cocotb or HDL code.
    Further :term:`forces <force>` will overwrite the value and leave the value forced.

    .. note::
        VHDL applies writes according to their definition.
        ``signal`` writes are set inertially, regardless of using this class;
        while ``variable`` writes are set immediately, regardless of using this class.

    .. note::
        Verilog :class:`!Force`\ s are always immediate.
        This also means that if there are multiple cocotb Tasks or multiple ``always`` blocks writing to the same object,
        the resulting value is non-deterministic.

    .. note::
        Issuing a :class:`!Force` and :class:`Release` in the same evaluation cycle in VHDL will result in the :class:`!Force` "winning".
    """

    def __init__(self, value: _ValueT) -> None:
        self.value = value

    def _dispatch(self, obj: ValueObjectBase[Any, _ValueT]) -> None:
        return obj._set_value(self.value, _GPISetAction.FORCE)


class Freeze(_Action[_ValueT]):
    r""":term:`Force <force>` the simulator object with its current value.

    Useful if you have done a :term:`deposit` and later decide to lock the value from changing.
    Does not change the current value of the simulation object.
    See :class:`Force` for information on behavior after this write completes.

    .. note::
        VHDL applies writes according to their definition.
        ``signal`` writes are set inertially, regardless of using this class;
        while ``variable`` writes are set immediately, regardless of using this class.

    .. note::
        Verilog :class:`Force`\ s are always immediate.
        This also means that if there are multiple cocotb Tasks or multiple ``always`` blocks writing to the same object,
        the resulting value is non-deterministic.

    .. note::
        Issuing a :class:`!Force` and :class:`Release` in the same evaluation cycle in VHDL will result in the :class:`!Force` "winning".
    """

    def _dispatch(self, obj: ValueObjectBase[Any, _ValueT]) -> None:
        return obj._set_value(obj._get_value(resolve=False), _GPISetAction.FORCE)


class Release(_Action[_ValueT]):
    r""":term:`Release <release>` a :term:`forced <force>` simulation object.

    Does not change the current value of the simulation object.
    See :class:`Deposit` for information on behavior after this write completes.

    .. note::
        VHDL applies writes according to their definition.
        ``signal`` writes are set inertially, regardless of using this class,
        while ``variable`` writes are set immediately, regardless of using this class.

    .. note::
        Verilog :class:`!Release`\ s are always immediate.
        This also means that if there are multiple cocotb Tasks or multiple ``always`` blocks writing to the same object,
        the resulting value is non-deterministic.

    .. note::
        Issuing a :class:`Force` and :class:`!Release` in the same evaluation cycle in VHDL will result in the :class:`!Force` "winning".

    .. note::
        Releasing a ``reg`` or ``logic`` in Verilog will leave the current value.
        Releasing a ``wire`` in Verilog will cause the value to be recomputed from the wire's drivers current values.
        Releasing a ``signal`` in VHDL will cause the value to be recomputed from the signal's drivers current value.
        Unconnected ``in`` ports and unconnected internal signals have no drivers and their value after :class:`!Release` will be ``U`` in VHDL and ``X`` in Verilog.
    """

    def _dispatch(self, obj: ValueObjectBase[Any, _ValueT]) -> None:
        return obj._set_value(obj._get_value(resolve=False), _GPISetAction.RELEASE)


class Immediate(_Action[_ValueT]):
    """:term:`Deposit <no-delay deposit>` a value on a simulator object without delay.

    The value of the signal will be changed immediately
    and should be able to be read back immediately following the write.
    Otherwise, behaves like :class:`Deposit`.

    .. note::
        VHDL applies writes according to their definition.
        ``signal`` writes are set inertially, regardless of using this class;
        while ``variable`` writes are set immediately, regardless of using this class.

    .. note::
        In Verilog, because these writes are immediate,
        if there are multiple cocotb Tasks or multiple ``always`` blocks writing to the same object,
        the resulting value is non-deterministic.
    """

    def __init__(self, value: _ValueT) -> None:
        self.value = value

    def _dispatch(self, obj: ValueObjectBase[Any, _ValueT]) -> None:
        return obj._set_value(self.value, _GPISetAction.NO_DELAY)


class _OldImmediate(_Action[_ValueT]):
    def __init__(self, value: _ValueT) -> None:
        self.value = value

    def _dispatch(self, obj: ValueObjectBase[Any, _ValueT]) -> None:
        return obj._set_value(self.value, _GPISetAction.OLD_IMMEDIATE)


_apply_writes_cb: TriggerCallback | None = None


_trust_inertial: bool = _env.get_bool("COCOTB_TRUST_INERTIAL_WRITES")
if _trust_inertial:

    def _apply_scheduled_writes() -> None:
        pass

    def _schedule_write(
        handle: ValueObjectBase[Any, Any],
        write_func: Callable[[int, _ValueT], None],
        action: _GPISetAction,
        value: _ValueT,
    ) -> None:
        # Trust the simulator and just write.
        write_func(action.value, value)

else:
    # A dictionary of pending (write_func, args), keyed by handle.
    # Writes are applied oldest to newest (least recently used).
    # Only the last scheduled write to a particular handle in a timestep is performed.
    _write_calls: dict[
        ValueObjectBase[Any, Any], tuple[Callable[[int, Any], None], _GPISetAction, Any]
    ] = {}

    def _apply_scheduled_writes() -> None:
        for func, action, value in _write_calls.values():
            func(action.value, value)
        _write_calls.clear()

        # Clear variable so the next scheduled writes re-primes ReadWrite()
        # for the next set of writes.
        global _apply_writes_cb
        _apply_writes_cb = None

    def _schedule_write(
        handle: ValueObjectBase[Any, Any],
        write_func: Callable[[int, _ValueT], None],
        action: _GPISetAction,
        value: _ValueT,
    ) -> None:
        if isinstance(current_gpi_trigger(), ReadWrite):
            # If we are already in the ReadWrite phase,
            # apply writes immediately as an optimization.
            write_func(action.value, value)
        elif action is _GPISetAction.DEPOSIT:
            # Queue write for the beginning of the next ReadWrite phase because we can't trust the simulator. =(
            _write_calls.pop(handle, None)
            _write_calls[handle] = (write_func, action, value)

            # Register ReadWrite to occur but do nothing. ReadWrite._do_callbacks() is
            # set up so _apply_scheduled_writes() executes first.
            global _apply_writes_cb
            if _apply_writes_cb is None:
                _apply_writes_cb = ReadWrite()._register(lambda: None)

        else:
            # If we are writing anything that isn't an inertial write,
            # it must be applied immediately.
            write_func(action.value, value)


#: Type returned by the :attr:`~ValueObjectBase.value` getter.
ValueGetT = TypeVar("ValueGetT")


#: Type accepted by the :attr:`~ValueObjectBase.value` setter and the :meth:`~ValueObjectBase.setimmediatevalue` method.
ValueSetT = TypeVar("ValueSetT")


class ValueObjectBase(SimHandleBase, Generic[ValueGetT, ValueSetT]):
    """Abstract base class for simulation objects that have a value.

    Inherits from :class:`SimHandleBase`.
    """

    @property
    def value(self) -> ValueGetT:
        """Get or set the value of the simulation object.

        :getter: Return the current value of the simulation object.

        :setter:
            Set the value of the simulation object.

            See :class:`Deposit`, :class:`Force`, :class:`Freeze`, :class:`Release`, and :class:`Immediate`
            for additional actions that can be taken when setting a value.
            These are used like so:

            .. code-block:: python

                dut.handle.value = 1  # default Deposit action
                dut.handle.value = Deposit(2)
                dut.handle.value = Force(3)
                dut.handle.value = Freeze()
                dut.handle.value = Release()
                dut.handle.value = Immediate(4)

            The types of values accepted, and any conversion done, are described by each simulation object type.
            A :exc:`TypeError` is raised if the value is of a type that cannot be converted to a simulation value,
            or if the simulation object is immutable.
            A :exc:`ValueError` is raised if the value is of the correct type, but the value fails to convert.
        """
        return self._get_value()

    @value.setter
    def value(
        self,
        value: ValueSetT
        | Deposit[ValueSetT]
        | Force[ValueSetT]
        | Freeze
        | Release
        | Immediate[ValueSetT]
        | _OldImmediate[ValueSetT],
    ) -> None:
        if isinstance(current_gpi_trigger(), ReadOnly):
            raise RuntimeError("Attempting settings a value during the ReadOnly phase.")
        if self.is_const:
            raise TypeError("Attempted setting an immutable object")
        if isinstance(value, _Action):
            return value._dispatch(self)
        else:
            # default to deposit without creating a new object
            return self._set_value(value, _GPISetAction.DEPOSIT)

    @abstractmethod
    def _get_value(self, *, resolve: bool = True) -> ValueGetT:
        """Return the current value of the simulation object.

        This is used to implement the :attr:`value` property getter.

        Args:
            resolve:
                Apply :envvar:`COCOTB_RESOLVE_X` to logic values if the
                ``resolve_x_on_read`` preview is enabled.
                :class:`Freeze` and :class:`Release` set this to ``False``
                to keep the simulator value.
        """

    @deprecated("`handle.get()` is deprecated. Use `handle.value` instead.")
    def get(self) -> ValueGetT:
        """Return the current value of the simulation object.

        .. deprecated:: 2.2
            Use :attr:`value` instead.
        """
        return self._get_value()

    @deprecated(
        "`handle.set(value)` is deprecated. Use `handle.value = value` instead."
    )
    def set(
        self,
        value: ValueSetT
        | Deposit[ValueSetT]
        | Force[ValueSetT]
        | Freeze
        | Release
        | Immediate[ValueSetT],
    ) -> None:
        """Set the value of the simulation object.

        .. deprecated:: 2.2
            Use ``handle.value = value`` instead.
        """
        self.value = value

    @deprecated("Use `handle.value = Immediate(...)` instead.")
    def setimmediatevalue(
        self,
        value: ValueSetT
        | Deposit[ValueSetT]
        | Force[ValueSetT]
        | Freeze
        | Release
        | Immediate[ValueSetT],
    ) -> None:
        r"""Set the value of the simulation object immediately.

        See :class:`Deposit`, :class:`Force`, :class:`Freeze`, :class:`Release`, and :class:`Immediate`
        for additional actions that can be taken when setting a value.

        Passing :class:`Deposit`\ s and unwrapped values is equivalent to assigning an :class:`Immediate` to :attr:`value`.

        .. deprecated:: 2.0
            Use ``handle.value = Immediate(...)`` instead.
            This could result in a change in behavior because prior to version 2.0 this function did not set values immediately.
        """
        if isinstance(value, Deposit):
            value = _OldImmediate(value.value)
        elif not isinstance(value, (Force, Freeze, Release, Immediate)):
            value = _OldImmediate(value)
        self.value = value

    @property
    def is_const(self) -> bool:
        """``True`` if the simulator object is immutable, e.g. a Verilog parameter or VHDL constant or generic."""
        return self._handle.get_const()

    @abstractmethod
    def _set_value(
        self,
        value: ValueSetT,
        action: _GPISetAction,
    ) -> None:
        """Schedule a write of the given value to a simulator object.

        Conversion from multiple Python types into a type understood by the simulator is expected.
        This is used to implement the :attr:`value` property setter and :meth:`setimmediatevalue`.
        Implementations can assume that handle isn't :meth:`const <is_const>`
        and the Scheduler is not in the :data:`ReadOnly <cocotb.SimPhase.READ_ONLY>` phase.

        Args:
            value: A value used to set the handle.
            action: Whether to deposit, force, or release the value on the handle.
        """


#: Type of value of each element in an :class:`ArrayObject`.
ElemValueT = TypeVar("ElemValueT")

#: Subtype of :class:`ValueObjectBase` returned when indexing an array object.
ChildObjectT = TypeVar("ChildObjectT", bound=ValueObjectBase[Any, Any])


class ArrayObject(
    ValueObjectBase[Array[ElemValueT], Union[Array[ElemValueT], Sequence[ElemValueT]]],
    _RangeableObjectMixin,
    Generic[ElemValueT, ChildObjectT],
):
    """A simulation object that is an array of value-having simulation objects.

    Inherits from :class:`SimHandleBase` and :class:`ValueObjectBase`.

    With Verilog simulation objects, unpacked vectors are mapped to this type.
    Packed vectors are typically mapped to :class:`LogicArrayObject`.

    With VHDL simulation objects, all arrayed objects that aren't ``std_(u)logic``,
    ``sfixed``, ``ufixed``, ``unsigned``, ``signed``, and ``string`` are mapped to this type.

    These objects can be iterated over to yield child objects:

    .. code-block:: python

        for child in dut.array_object:
            print(child._path)

    A particular child can be retrieved using its index:

    .. code-block:: python

        child = dut.array_object[0]

        # reversed iteration over children
        for child_idx in reversed(dut.array_object.range):
            dut.array_object[child_idx]

    Getting :attr:`~ValueObjectBase.value` returns an :class:`~cocotb.types.Array`.
    Given the HDL array ``arr``, getting the value is equivalent to:

    +--------------+---------------------+--------------------------------------------------------------------------------------------------+
    | Verilog      | VHDL                | ``arr.value`` is equivalent to                                                                   |
    +==============+=====================+==================================================================================================+
    | ``arr[4:7]`` | ``arr(4 to 7)``     | ``Array([arr[4].value, arr[5].value, arr[6].value, arr[7].value], range=Range(4, 'to', 7))``     |
    +--------------+---------------------+--------------------------------------------------------------------------------------------------+
    | ``arr[7:4]`` | ``arr(7 downto 4)`` | ``Array([arr[7].value, arr[6].value, arr[5].value, arr[4].value], range=Range(7, 'downto', 4))`` |
    +--------------+---------------------+--------------------------------------------------------------------------------------------------+

    Setting :attr:`~ValueObjectBase.value` takes a :class:`~collections.abc.Sequence`-like value:
    an :class:`.Array`, :class:`list`, or :class:`tuple`.
    The simulation object is set, element-by-element, left-to-right, using the corresponding element of the value.
    The indexes of the value and the simulation object are not taken into account, only position.
    A :exc:`TypeError` is raised if the value is of a type that can't be assigned to the simulation object.
    Exceptions from setting the value of array elements are propagated up,
    so the actual set of exceptions possible is greater than this.

    .. warning::
        Assigning a value to a sub-handle:

        - **Wrong**: ``dut.some_array.value[0] = 1`` (gets value as an Array, updates index 0, then throws it away)
        - **Correct**: ``dut.some_array[0].value = 1``
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)
        self._sub_handles: dict[int, ChildObjectT] = {}

    def _get_value(self, *, resolve: bool = True) -> Array[ElemValueT]:
        r = self.range
        return Array._from_handle(
            value=[self[i]._get_value(resolve=resolve) for i in r],
            range=r,
        )

    def _set_value(
        self,
        value: Array[ElemValueT] | Sequence[ElemValueT],
        action: _GPISetAction,
    ) -> None:
        if len(value) != len(self):
            raise ValueError(
                f"Assigning list of length {len(value)} to object {self._name} of length {len(self)}"
            )
        for elem, self_idx in zip(value, self.range):
            self[self_idx]._set_value(elem, action)

    def __getitem__(self, index: int) -> ChildObjectT:
        if isinstance(index, slice):
            raise TypeError("Slicing is not supported")
        try:
            return self._sub_handles[index]
        except KeyError:
            pass
        new_handle = self._handle.get_handle_by_index(index)
        if new_handle is None:
            raise IndexError(f"{self._path} contains no object at index {index}")
        path = self._path + "[" + str(index) + "]"
        value = cast("ChildObjectT", _make_sim_object(new_handle, path))
        self._sub_handles[index] = value
        return value

    def __iter__(self) -> Iterator[ChildObjectT]:
        for i in self.range:
            yield self[i]


class _NonIndexableValueObjectBase(ValueObjectBase[ValueGetT, ValueSetT]):
    """ValueObject that is treated as a single object in the GPI.

    NonArrayValueObjects support :meth:`value_change` triggers.
    """

    @cached_property
    def value_change(self) -> ValueChange:
        """A trigger which fires whenever the value changes."""
        if self.is_const:
            raise TypeError("Can't get ValueChange on immutable signal.")
        return ValueChange._make(self)

    @cached_property
    def _edge(self) -> Edge:
        if self.is_const:
            raise TypeError("Can't get Edge on immutable signal.")
        return Edge._make(self)


def _get_logic_binstr(obj: SimHandleBase, resolve: bool) -> str:
    binstr = obj._handle.get_signal_val_binstr()
    # READ_RESOLVER changes with the resolve_x_on_read and strict_resolve previews.
    resolver = _resolve.READ_RESOLVER
    if resolver is None or not resolve:
        return binstr
    try:
        return resolver(binstr)
    except ValueError as e:
        raise ValueError(f"{obj._path}: {e}") from None


class LogicObject(
    _NonIndexableValueObjectBase[Logic, Union[Logic, int, str, LogicArray]]
):
    """A scalar logic simulation object.

    Inherits from :class:`SimHandleBase` and :class:`ValueObjectBase`.

    Verilog data types that map to this object:

        * ``logic``
        * ``bit``

    VHDL types that map to this object:

        * ``std_logic``
        * ``std_ulogic``
        * ``bit``

    The :attr:`~ValueObjectBase.value` of this object is a :class:`.Logic`.
    It can be set using a :class:`.Logic`-like value: a :class:`.Logic`, :class:`int`, :class:`str`, or a single-bit :class:`.LogicArray`.
    A :exc:`TypeError` is raised if the value is of a type that can't be assigned to the simulation object, or readily converted into a type that can.
    A :exc:`ValueError` is raised if the value would not fit in the bounds of the simulation object.
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def _set_value(
        self,
        value: Logic | int | str | LogicArray,
        action: _GPISetAction,
    ) -> None:
        value_: str
        if isinstance(value, (int, str)):
            value_ = str(Logic(value))

        elif isinstance(value, LogicArray):
            if len(value) != 1:
                raise ValueError(
                    f"Cannot assign value of length {len(value)} to handle of length 1"
                )
            value_ = str(value)

        elif isinstance(value, Logic):
            value_ = str(value)

        else:
            raise TypeError(
                f"Unsupported type for value assignment: {type(value)} ({value!r})"
            )

        _schedule_write(self, self._handle.set_signal_val_binstr, action, value_)

    def _get_value(self, *, resolve: bool = True) -> Logic:
        binstr = _get_logic_binstr(self, resolve)
        return Logic(binstr)

    @cached_property
    def rising_edge(self) -> RisingEdge:
        """A trigger which fires whenever the value changes to a ``1``."""
        if self.is_const:
            raise TypeError("Can't get RisingEdge on immutable signal")
        return RisingEdge._make(self)

    @cached_property
    def falling_edge(self) -> FallingEdge:
        """A trigger which fires whenever the value changes to a ``0``."""
        if self.is_const:
            raise TypeError("Can't get FallingEdge on immutable signal")
        return FallingEdge._make(self)

    @deprecated(
        "`len(handle)` on non-array-like objects is deprecated. Use `handle.size` instead."
    )
    def __len__(self) -> int:
        return self.size

    @property
    def size(self) -> int:
        """Return the number of bits in the simulation object.

        .. versionadded:: 2.1
        """
        return 1

    @deprecated(
        "`int(handle)` casts have been deprecated. Use `int(handle.value)` instead."
    )
    def __int__(self) -> int:
        return int(self.value)

    @deprecated(
        "`str(handle)` casts have been deprecated. Use `str(handle.value)` instead."
    )
    def __str__(self) -> str:
        return str(self.value)


class _SignednessObjectMixin(SimHandleBase):
    @property
    def is_signed(self) -> bool:
        """Return ``True`` when the object is a signed integer.

        .. versionadded:: 2.1
        """
        return self._handle.get_signed()


class _SizedObjectMixin(SimHandleBase):
    @property
    def size(self) -> int:
        """Return the number of bits in the simulation object.

        .. versionadded:: 2.2
        """
        return self._handle.get_num_elems()


class _LogicVectorObjectBase(
    _NonIndexableValueObjectBase[LogicArray, Union[LogicArray, Logic, int, str]],
    _SignednessObjectMixin,
    _SizedObjectMixin,
):
    """Base class for simulation objects whose value is a :class:`.LogicArray`."""

    @abstractmethod
    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def _set_value(
        self,
        value: LogicArray | Logic | int | str,
        action: _GPISetAction,
    ) -> None:
        value_: str
        if isinstance(value, int):
            width = self.size
            min_val, max_val = _int_bounds(width, None)

            if not min_val <= value <= max_val:
                raise ValueError(
                    f"Int value ({value!r}) out of range for assignment of {width!r}-bit signal ({self._name!r})"
                )

            if width <= 32:
                return _schedule_write(
                    self, self._handle.set_signal_val_int, action, value
                )
            else:
                if value < 0:
                    value += 1 << width
                value_ = f"{value:0{width}b}"
                return _schedule_write(
                    self, self._handle.set_signal_val_binstr, action, value_
                )

        elif isinstance(value, str):
            value_ = value.replace("_", "")  # remove visual separators
            value_ = value_.upper()  # normalize to uppercase
            nonliterals = set(value_) - _str_literals
            if nonliterals:
                nonliteral_str = ", ".join(repr(c) for c in sorted(nonliterals))
                raise ValueError(
                    f"String literal contains invalid logic values: {nonliteral_str}"
                )

        elif isinstance(value, (LogicArray, Logic)):
            value_ = str(value)

        else:
            raise TypeError(
                f"Unsupported type for value assignment: {type(value)} ({value!r})"
            )

        if len(value_) != self.size:
            raise ValueError(
                f"Cannot assign value of length {len(value_)} to handle of length {self.size}"
            )
        _schedule_write(self, self._handle.set_signal_val_binstr, action, value_)

    def _get_value(self, *, resolve: bool = True) -> LogicArray:
        binstr = _get_logic_binstr(self, resolve)
        return LogicArray._from_handle(value=binstr)

    @deprecated(
        "`int(handle)` casts have been deprecated. Use `int(handle.value)` instead."
    )
    def __int__(self) -> int:
        return int(self.value)

    @deprecated(
        "`str(handle)` casts have been deprecated. Use `str(handle.value)` instead."
    )
    def __str__(self) -> str:
        return str(self.value)

    @property
    def _min_val(self) -> int:
        # Backwards compatibility. Always wrap negative values.
        return -(2 ** (self.size - 1))

    @property
    def _max_val(self) -> int:
        # Backwards compatibility. Always wrap negative values.
        return (2**self.size) - 1

    @cached_property
    def rising_edge(self) -> RisingEdge:
        """A trigger which fires whenever the value changes to a ``1``."""
        if self.size != 1:
            raise TypeError(f"Can't get RisingEdge on {self.size}-bit signal")
        if self.is_const:
            raise TypeError("Can't get RisingEdge on immutable signal")
        return RisingEdge._make(cast("LogicArrayObject | PackedObject[Any]", self))

    @cached_property
    def falling_edge(self) -> FallingEdge:
        """A trigger which fires whenever the value changes to a ``0``."""
        if self.size != 1:
            raise TypeError(f"Can't get FallingEdge on {self.size}-bit signal")
        if self.is_const:
            raise TypeError("Can't get FallingEdge on immutable signal")
        return FallingEdge._make(cast("LogicArrayObject | PackedObject[Any]", self))


class _LogicArrayObjectBase(
    _LogicVectorObjectBase, _RangeableObjectMixin, Generic[ChildObjectT]
):
    @cached_property
    def _sub_handles(self) -> dict[int, ChildObjectT]:
        # Lazily create this as it's unlikely that users will access children of logic arrays or vectors directly.
        return {}

    def __getitem__(self, index: int) -> ChildObjectT:
        if isinstance(index, slice):
            raise TypeError("Slice indexing is not supported")
        try:
            return self._sub_handles[index]
        except KeyError:
            pass
        handle = self._handle.get_handle_by_index(index)
        if handle is None:
            raise IndexError(f"{self._path} contains no object at index {index}")
        path = f"{self._path}[{index}]"
        res = cast("ChildObjectT", _make_sim_object(handle, path))
        self._sub_handles[index] = res
        return res


class PackedObject(_LogicVectorObjectBase, Generic[ChildObjectT]):
    """Base class of packed Verilog simulation objects.

    Every packed Verilog object is one of :class:`PackedArrayObject`,
    :class:`PackedStructObject`, or :class:`PackedUnionObject`.
    Use ``isinstance(handle, PackedObject)`` to match any of them.

    .. versionchanged:: 2.2
        Became the abstract base class of :class:`PackedArrayObject`,
        :class:`PackedStructObject`, and :class:`PackedUnionObject`.
    """

    @abstractmethod
    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)


class PackedArrayObject(
    PackedObject[ChildObjectT],
    _LogicArrayObjectBase[ChildObjectT],
    Generic[ChildObjectT],
):
    """A packed Verilog array or vector simulation object.

    Verilog types that map to this object:

        * All packed vectors, including packed vectors of packed structs, unions, and enums.

    For example, each of these SystemVerilog objects is presented as a :class:`!PackedArrayObject`:

    .. code-block:: systemverilog

        logic [7:0] my_vec;               // packed vector
        logic [3:0][7:0] my_vec_2d;       // multi-dimensional packed vector
        my_struct_t [1:0] my_struct_vec;  // packed vector of packed structs
        my_union_t [1:0] my_union_vec;    // packed vector of packed unions

    .. note::
        Some Verilog simulators flatten packed objects into one-dimensional vectors.
        Those simulators will present those packed objects as this type regardless whether they were structs, unions, vectors, or enums.

    Elements of the outermost packed dimension may be accessed by index.
    An :class:`IndexError` is raised if no element exists at the given index.

    .. code-block:: python

        bit_0 = dut.my_vec[0]

    The :attr:`~ValueObjectBase.value` of this object is a :class:`.LogicArray`.
    Setting the :attr:`!value` of this object can be done with a :class:`.LogicArray`,
    :class:`str`, :class:`int`, or a :class:`.Logic` if the object represents a single bit.

    .. versionadded:: 2.2
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def __len__(self) -> int:
        if cocotb_previews.is_enabled(
            cocotb_previews.Feature.HANDLE_LEN_IS_SUBELEMENTS
        ):
            return len(self.range)
        return self.size


class _PackedStructUnionObjectBase(PackedObject[ChildObjectT], Generic[ChildObjectT]):
    """Base class of packed struct and union simulation objects."""

    _kind: str

    @abstractmethod
    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    @cached_property
    def _members(self) -> dict[str, ChildObjectT]:
        members: dict[str, ChildObjectT] = {}
        for thing in self._handle.iterate(cocotb.simulator.OBJECTS):
            name = thing.get_name_string()
            path = f"{self._path}.{name}"
            try:
                hdl = _make_sim_object(thing, path)
            except NotImplementedError:
                self._log.exception(
                    "Unable to construct a SimHandle object for %s", path
                )
                continue
            members[name] = cast("ChildObjectT", hdl)
        return members

    @property
    def range(self) -> Range:
        raise TypeError(f"{self._path} is a packed {self._kind} and has no range")

    @property
    def left(self) -> int:
        raise TypeError(f"{self._path} is a packed {self._kind} and has no range")

    @property
    def right(self) -> int:
        raise TypeError(f"{self._path} is a packed {self._kind} and has no range")

    @property
    def direction(self) -> str:
        raise TypeError(f"{self._path} is a packed {self._kind} and has no range")

    def _keys(self) -> Iterable[str]:
        """Iterate over the names of the members.

        :meta public:
        """
        return self._members.keys()

    def _values(self) -> Iterable[ChildObjectT]:
        """Iterate over the member objects.

        :meta public:
        """
        return self._members.values()

    def _items(self) -> Iterable[tuple[str, ChildObjectT]]:
        """Iterate over ``(name, object)`` tuples of the members.

        :meta public:
        """
        return self._members.items()

    def __setattr__(self, name: str, value: object) -> None:
        # private attributes and data descriptors such as ``value`` pass through
        if name.startswith("_") or hasattr(getattr(type(self), name, None), "__set__"):
            return object.__setattr__(self, name, value)

        try:
            getattr(self, name)
        except AttributeError:
            raise AttributeError(
                f"Cannot set attribute {name!r} on simulation object {self._path}. No such member exists."
            ) from None
        else:
            raise AttributeError(
                f"Cannot set attribute {name!r} on simulation object {self._path}. Did you forget to add `.value`?"
            )

    def __getattr__(self, name: str) -> ChildObjectT:
        if name.startswith("_"):
            return object.__getattribute__(self, name)
        try:
            return self[name]
        except KeyError:
            raise AttributeError(
                f"{self._path} contains no member named {name}"
            ) from None

    def __getitem__(self, key: str) -> ChildObjectT:
        if not isinstance(key, str):
            raise TypeError(
                f"{self._path} is a packed {self._kind} and cannot be indexed by position. Access members by name instead."
            )
        if (member := self._members.get(key)) is not None:
            return member
        new_handle = self._handle.get_handle_by_name(key)
        if new_handle is None:
            raise KeyError(f"{self._path} contains no member named {key}")
        member = cast(
            "ChildObjectT",
            _make_sim_object(new_handle, f"{self._path}.{key}"),
        )
        self._members[key] = member
        return member

    def __iter__(self) -> Iterator[ChildObjectT]:
        return iter(self._values())

    def __dir__(self) -> Iterable[str]:
        return set(super().__dir__()) | set(self._keys())

    def __len__(self) -> int:
        if cocotb_previews.is_enabled(
            cocotb_previews.Feature.HANDLE_LEN_IS_SUBELEMENTS
        ):
            raise TypeError(f"{self._path} is a packed {self._kind} and has no length")
        warnings.warn(
            "`len(handle)` on packed structs and unions is deprecated. Use `handle.size` for the number of bits.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.size


class PackedStructObject(_PackedStructUnionObjectBase):
    """A packed Verilog struct simulation object.

    SystemVerilog signals that are presented as a :class:`!PackedStructObject`:

    .. code-block:: systemverilog

        typedef struct packed {
            logic [3:0] opcode;
            logic [7:0] data;
        } my_struct_t;

        my_struct_t my_struct;             // Packed struct instance
        my_struct_t my_struct_array[2];    // Vector of packed structs
        my_struct_array[0];                // Elements of the vector are packed struct instances

    The whole struct can be read and written as a :class:`.LogicArray` through :attr:`value`.
    Setting the :attr:`!value` of this object can be done with a :class:`.LogicArray`,
    :class:`str`, :class:`int`, or a :class:`.Logic` if the object is a single bit wide.

    The :attr:`size` is its width in bits.
    A packed struct has no range and cannot be indexed by position:
    :attr:`range` and index access with an :class:`int` raise :exc:`TypeError`.

    Members are found by name with either attribute syntax or index syntax.

    .. code-block:: python

        dut.my_struct.field  # attribute syntax
        dut.my_struct["field"]  # index syntax

    A member whose name collides with an attribute of this class, such as ``value`` or ``size``,
    is only reachable with index syntax.
    Accessing a non-existent member with attribute syntax raises :exc:`AttributeError`,
    and with index syntax raises :exc:`KeyError`.
    Iteration yields the member objects in no particular order.

    .. note::
        Simulators which flatten packed structs into plain vectors present them as :class:`PackedArrayObject` instead.

    .. versionadded:: 2.2
    """

    _kind = "struct"

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)


class PackedUnionObject(_PackedStructUnionObjectBase):
    """A packed Verilog union simulation object.

    SystemVerilog signals that are presented as a :class:`!PackedUnionObject`:

    .. code-block:: systemverilog

        typedef union packed {
            logic [15:0] word;
            logic [1:0][7:0] bytes;
        } my_union_t;

        my_union_t my_union;             // Packed union instance
        my_union_t my_union_array[2];    // Vector of packed unions
        my_union_array[0];               // Elements of the vector are packed union instances

    The whole union is read and written as a :class:`.LogicArray` through :attr:`value`.
    Setting the :attr:`!value` of this object can be done with a :class:`.LogicArray`,
    :class:`str`, :class:`int`, or a :class:`.Logic` if the object is a single bit wide.

    The :attr:`size` is its width in bits.
    A packed union has no range and cannot be indexed by position:
    :attr:`range` and index access with an :class:`int` raise :exc:`TypeError`.

    Members are found by name with either attribute syntax or index syntax.

    .. code-block:: python

        dut.my_union.field  # attribute syntax
        dut.my_union["field"]  # index syntax

    A member whose name collides with an attribute of this class, such as ``value`` or ``size``,
    is only reachable with index syntax.
    Accessing a non-existent member with attribute syntax raises :exc:`AttributeError`,
    and with index syntax raises :exc:`KeyError`.
    Iteration yields the member objects in no particular order.

    .. note::
        Simulators which flatten packed unions into plain vectors present them as :class:`PackedArrayObject` instead.

    .. versionadded:: 2.2
    """

    _kind = "union"

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)


class LogicArrayObject(_LogicArrayObjectBase[LogicObject]):
    """A logic array simulation object.

    Inherits from :class:`SimHandleBase` and :class:`ValueObjectBase`.

    Verilog packed vectors map to :class:`PackedArrayObject`,
    and packed structs and unions to :class:`PackedStructObject` and :class:`PackedUnionObject`.
    Unpacked vectors of type ``logic`` and ``bit`` map to :class:`ArrayObject`.

    VHDL types that map to this object:

        * ``std_logic_vector`` and ``std_ulogic_vector``
        * ``unsigned``
        * ``signed``
        * ``ufixed``
        * ``sfixed``
        * ``float``

    Individual bits may be accessed by index.
    The result is a :class:`LogicObject`.
    An :class:`IndexError` is raised if no bit exists at the given index.

    .. code-block:: python

        bit_0 = dut.my_vec[0]

    The :attr:`~ValueObjectBase.value` of this object is a :class:`.LogicArray`.
    It can be set using a :class:`.LogicArray`-like value: a :class:`.LogicArray`, :class:`.Logic`, :class:`int`, or :class:`str`.
    A :exc:`TypeError` is raised if the value is of a type that can't be assigned to the simulation object, or readily converted into a type that can.
    A :exc:`ValueError` is raised if the value would not fit in the bounds of the simulation object.

    .. versionchanged:: 2.0
        Using :class:`ctypes.Structure` objects to set values was removed.
        Convert the struct object to a :class:`~cocotb.types.LogicArray` before assignment using
        ``LogicArray("".join(format(int(byte), "08b") for byte in bytes(struct_obj)))`` instead.

    .. versionchanged:: 2.0
        Using :class:`dict` objects to set values was removed.
        Convert the dictionary to an integer before assignment using
        ``sum(v << (d['bits'] * i) for i, v in enumerate(d['values']))`` instead.

    .. versionchanged:: 2.0
        Setting the simulation object's value with an :class:`int` value too large to fit in the vector results in a :exc:`ValueError` instead of an :exc:`OverflowError`.

    .. versionchanged:: 2.1
        Verilog packed objects no longer map to this type, but to :class:`PackedArrayObject`, :class:`PackedStructObject`, or :class:`PackedUnionObject` instead.
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)


class RealObject(_NonIndexableValueObjectBase[float, float], _SizedObjectMixin):
    """A floating point simulation object.

    Inherits from :class:`SimHandleBase` and :class:`ValueObjectBase`.

    This type is used when a ``real`` object in VHDL or ``float`` object in Verilog is seen.
    They are assumed to be IEEE 754 double precision floating point types.

    The :attr:`~ValueObjectBase.value` of this object is a :class:`float`.
    It can be set using a :class:`float` or :class:`int` value; a :exc:`TypeError` is raised for any other type.
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def _set_value(
        self,
        value: float,
        action: _GPISetAction,
    ) -> None:
        if not isinstance(value, (float, int)):
            raise TypeError(
                f"Unsupported type for real value assignment: {type(value)} ({value!r})"
            )

        _schedule_write(self, self._handle.set_signal_val_real, action, value)

    def _get_value(self, *, resolve: bool = True) -> float:
        return self._handle.get_signal_val_real()

    @deprecated(
        "`float(handle)` casts have been deprecated. Use `float(handle.value)` instead."
    )
    def __float__(self) -> float:
        return self.value


class EnumObject(
    _NonIndexableValueObjectBase[int, int],
    _SignednessObjectMixin,
    _SizedObjectMixin,
):
    """An enumeration simulation object.

    Inherits from :class:`SimHandleBase` and :class:`ValueObjectBase`.

    This type is used when an enumerated-type simulation object is seen that aren't a "logic" or similar type.
    The value of this object is represented with an :class:`int`.

    For VHDL objects, the value being represented is the enumeration value at the integer index into the original ``type`` declaration,
    as if it were a 0-based array.

    For Verilog objects, enumerations are little more than named integer values.
    There may be many enumeration values that a given :class:`int` value represents.

    The :attr:`~ValueObjectBase.value` of this object is an :class:`int` and it is set using an :class:`int`.
    A :exc:`TypeError` is raised if the value is any type other than :class:`int`,
    and a :exc:`ValueError` if it would not fit in the underlying integer.

    .. note::
        There is currently no support for getting the enumeration names or values.

    .. versionchanged:: 2.0
        Setting the simulation object's value with a value too large to fit in the underlying integer results in a :exc:`ValueError` instead of an :exc:`OverflowError`.
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def _set_value(
        self,
        value: int,
        action: _GPISetAction,
    ) -> None:
        if not isinstance(value, int):
            raise TypeError(
                f"Unsupported type for enum value assignment: {type(value)} ({value!r})"
            )

        width = self.size
        min_val, max_val = _int_bounds(width, self.is_signed)

        if not min_val <= value <= max_val:
            raise ValueError(
                f"Int value ({value!r}) out of range for assignment of enum signal ({self._name!r})"
            )

        if width <= 32:
            # set_signal_val_int is limited to 32 bits.
            return _schedule_write(self, self._handle.set_signal_val_int, action, value)
        else:
            if value < 0:
                value += 1 << width
            return _schedule_write(
                self,
                self._handle.set_signal_val_binstr,
                action,
                format(value, f"0{width}b"),
            )

    def _get_value(self, *, resolve: bool = True) -> int:
        width = self.size
        if width <= 32:
            res = self._handle.get_signal_val_long()
            # The signed 32-bit result may not sign-extend narrow signed objects.
            if self.is_signed:
                if res >= 1 << (width - 1):
                    res -= 1 << width
            # Large unsigned values may appear as negatives.
            elif res < 0:
                res += 1 << width
        else:
            res = int(self._handle.get_signal_val_binstr(), 2)
            # binstr is always unsigned, so if this is a signed object, adjust large values down to negatives.
            if self.is_signed and res >= 1 << (width - 1):
                res -= 1 << width
        return res

    @deprecated(
        "`int(handle)` casts have been deprecated. Use `int(handle.value)` instead."
    )
    def __int__(self) -> int:
        return int(self.value)

    @deprecated(
        "`len(handle)` on non-array-like objects is deprecated. Use `handle.size` instead."
    )
    def __len__(self) -> int:
        return self.size


class IntegerObject(
    _NonIndexableValueObjectBase[int, int],
    _SignednessObjectMixin,
    _SizedObjectMixin,
):
    """An integer simulation object.

    Inherits from :class:`SimHandleBase` and :class:`ValueObjectBase`.

    Verilog types that map to this object:

        * ``byte``
        * ``shortint``
        * ``int``
        * ``longint``

    .. note::
        This type is *not* used for the 4-state Verilog integer types ``integer`` and ``time``.
        Those types will typically map to :class:`.LogicArrayObject`.

    VHDL types that map to this object:

        * ``integer``
        * ``natural``
        * ``positive``

    The :attr:`~ValueObjectBase.value` of this object is an :class:`int` and it is set using an :class:`int`.
    A :exc:`TypeError` is raised if the value is any type other than :class:`int`,
    and a :exc:`ValueError` if it would not fit in the underlying integer.

    You can obtain the bit-width of the integer using :attr:`size`,
    and the signedness using the :attr:`is_signed` property.

    .. code-block:: python

        width = dut.integer_object.size
        is_signed = dut.integer_object.is_signed

    .. warning::
        Occasionally, type detection (especially in Verilog sources) will not be able to distinguish between an
        :class:`!IntegerObject`, :class:`!EnumObject`, or :class:`!LogicArrayObject`.
        The other two types have the same :attr:`!is_signed` and :attr:`!size` properties as this type,
        so this should be un-observable except in edge cases.

    .. versionchanged:: 2.0
        Setting the simulation object's value with a value too large to fit in the underlying integer results in a :exc:`ValueError` instead of an :exc:`OverflowError`.

    .. versionchanged:: 2.1
        Integers were previously assumed to be signed and 32-bits wide.
        Signedness and bit-width are now determined based on the simulation object.
        This may cause changes in behavior, but in the direction of better correctness.
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def _set_value(
        self,
        value: int,
        action: _GPISetAction,
    ) -> None:
        if not isinstance(value, int):
            raise TypeError(
                f"Unsupported type for integer value assignment: {type(value)} ({value!r})"
            )

        width = self.size
        min_val, max_val = _int_bounds(width, self.is_signed)

        if not min_val <= value <= max_val:
            raise ValueError(
                f"Int value ({value!r}) out of range for assignment of integer signal ({self._name!r})"
            )

        if width <= 32:
            # set_signal_val_int is limited to 32 bits.
            return _schedule_write(self, self._handle.set_signal_val_int, action, value)
        else:
            if value < 0:
                value += 1 << width
            value_ = format(value, f"0{width}b")

            return _schedule_write(
                self,
                self._handle.set_signal_val_binstr,
                action,
                value_,
            )

    def _get_value(self, *, resolve: bool = True) -> int:
        width = self.size
        if width <= 32:
            res = self._handle.get_signal_val_long()
            # The signed 32-bit result may not sign-extend narrow signed objects.
            if self.is_signed:
                if res >= 1 << (width - 1):
                    res -= 1 << width
            # Large unsigned values may appear as negatives.
            elif res < 0:
                res += 1 << width
        else:
            res = int(self._handle.get_signal_val_binstr(), 2)
            # This is always unsigned, so if this is a signed object, adjust large values down to negatives.
            if self.is_signed and res >= 1 << (width - 1):
                res -= 1 << width
        return res

    @deprecated(
        "`int(handle)` casts have been deprecated. Use `int(handle.value)` instead."
    )
    def __int__(self) -> int:
        return self.value

    @deprecated(
        "`len(handle)` on non-array-like objects is deprecated. Use `handle.size` instead."
    )
    def __len__(self) -> int:
        return self.size


class StringObject(
    _NonIndexableValueObjectBase[bytes, bytes],
    _RangeableObjectMixin,
):
    r"""A string simulation object.

    Inherits from :class:`SimHandleBase` and :class:`ValueObjectBase`.

    This type is used when a ``string`` (VHDL or Verilog) simulation object is seen.

    The :attr:`~ValueObjectBase.value` of this object is a :class:`bytes`.
    It can be set using a :class:`bytes` or :class:`bytearray` value; a :exc:`TypeError` is raised for any other type.

    When the value's length is less than the simulation object's,
    the value is padded with NUL (``'\0'``) characters up to the appropriate length.
    When the value's length is greater than the simulation object's,
    the value is truncated without a NUL terminator to the appropriate length,
    without warning.

    Strings in both Verilog and VHDL are byte arrays without any particular encoding.
    Encoding must be done to turn Python strings into byte arrays.
    Because `there are many encodings <https://docs.python.org/3/library/codecs.html#standard-encodings>`_,
    this step is left up to the user.

    An example of how encoding and decoding could be accomplished using an ASCII string.

    .. code-block:: python

        # lowercase a string
        value = dut.string_handle.value.decode("ascii")
        value = value.lower()
        dut.string_handle.value = value.encode("ascii")

    .. versionchanged:: 1.4
        Takes :class:`bytes` instead of :class:`str`.
        Users are now expected to choose an encoding when using these objects.
    """

    def __init__(self, handle: cocotb.simulator.sim_obj, path: str | None) -> None:
        super().__init__(handle, path)

    def _set_value(
        self,
        value: bytes,
        action: _GPISetAction,
    ) -> None:
        if not isinstance(value, (bytes, bytearray)):
            raise TypeError(
                f"Unsupported type for string value assignment: {type(value)} ({value!r})"
            )
        _schedule_write(self, self._handle.set_signal_val_str, action, value)

    def _get_value(self, *, resolve: bool = True) -> bytes:
        return self._handle.get_signal_val_str()

    @deprecated(
        '`str(handle)` casts have been deprecated. Use `handle.value.decode("ascii")` instead.'
    )
    def __str__(self) -> str:
        return self.value.decode("ascii")


class FixedStringObject(StringObject):
    """A fixed-length string simulation object.

    This type is used when a VHDL `string` simulation object is seen.
    This is because in VHDL string are fixed-length unlike Verilog string

    Getting and setting :attr:`~ValueObjectBase.value` works the same as :class:`StringObject`,
    except that a value longer than the simulation object raises :exc:`ValueError`.
    """

    def _set_value(
        self,
        value: bytes,
        action: _GPISetAction,
    ) -> None:
        max_len = len(self)

        if len(value) > max_len:
            raise ValueError(
                f"String {value!r} (length {len(value)}) is too long "
                f"for fixed string of size {max_len}."
            )

        super()._set_value(value, action)


_ConcreteHandleTypes = Union[
    HierarchyObject,
    HierarchyArrayObject[SimHandleBase],
    LogicObject,
    LogicArrayObject,
    PackedArrayObject,
    PackedStructObject,
    PackedUnionObject,
    ArrayObject[Any, ValueObjectBase[Any, Any]],
    RealObject,
    IntegerObject,
    EnumObject,
    StringObject,
]


_handle2obj: dict[
    cocotb.simulator.sim_obj,
    _ConcreteHandleTypes,
] = {}

_type2cls: dict[int, type[_ConcreteHandleTypes]] = {
    cocotb.simulator.MODULE: HierarchyObject,
    cocotb.simulator.STRUCTURE: HierarchyObject,
    cocotb.simulator.PACKED_ARRAY: PackedArrayObject,
    cocotb.simulator.PACKED_STRUCT: PackedStructObject,
    cocotb.simulator.PACKED_UNION: PackedUnionObject,
    cocotb.simulator.LOGIC: LogicObject,
    cocotb.simulator.LOGIC_ARRAY: LogicArrayObject,
    cocotb.simulator.NETARRAY: ArrayObject[Any, ValueObjectBase[Any, Any]],
    cocotb.simulator.REAL: RealObject,
    cocotb.simulator.INTEGER: IntegerObject,
    cocotb.simulator.ENUM: EnumObject,
    cocotb.simulator.STRING: StringObject,
    cocotb.simulator.FIXED_STRING: FixedStringObject,
    cocotb.simulator.GENARRAY: HierarchyArrayObject[SimHandleBase],
    cocotb.simulator.PACKAGE: HierarchyObject,
}


def _make_sim_object(
    handle: cocotb.simulator.sim_obj, path: str | None = None
) -> SimHandleBase:
    """Factory function to create the correct type of `SimHandle` object.

    Args:
        handle: The GPI handle to the simulator object.
        path: Path to this handle.

    Returns:
        An appropriate :class:`SimHandleBase` object.

    Raises:
        NotImplementedError: If no matching object for GPI type could be found.
    """

    # Enforce singletons since it's possible to retrieve handles avoiding
    # the hierarchy by getting driver/load information
    try:
        return _handle2obj[handle]
    except KeyError:
        pass

    t = handle.get_type()
    if (cls := _type2cls.get(t)) is None:
        raise NotImplementedError(
            f"Couldn't find a matching object for GPI type {handle.get_type_string()}({t}) (path={path})"
        )
    obj = cls(handle, path)
    _handle2obj[handle] = obj
    return obj


class _FakeSimHandle(SimHandleBase):
    def __init__(self) -> None: ...
    def __getattr__(self, name: str) -> Any:
        raise TypeError("_FakeSimHandle cannot be used")

    def __setattr__(self, name: str, value: Any) -> None:
        raise TypeError("_FakeSimHandle cannot be used")
