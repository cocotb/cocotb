# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import operator
from abc import abstractmethod
from collections.abc import Iterable, Iterator
from typing import Generic, TypeVar, overload

from cocotb.types._range import Range

T_co = TypeVar("T_co", covariant=True)
T = TypeVar("T")


class AbstractArray(Generic[T_co]):
    r"""Abstract base class for non-mutating Array-like collections.

    Arrays are similar to :class:`~collections.abc.Sequence`\ s,
    but their size cannot change after creation and they support arbitrary indexing schemes.

    Abstract methods
    ^^^^^^^^^^^^^^^^

    * :attr:`range`
    * :meth:`!__getitem__`

    Mixin methods
    ^^^^^^^^^^^^^

    * :attr:`left`, :attr:`right`, and :attr:`direction`
    * :meth:`!__len__`
    * :meth:`!__iter__` and :meth:`!__reversed__`
    * :meth:`!__contains__`
    * :meth:`index` and :meth:`count`
    """

    @property
    def left(self) -> int:
        """Leftmost index of the array."""
        return self.range.left

    @property
    def direction(self) -> str:
        """``"to"`` if indexes are ascending, ``"downto"`` otherwise."""
        return self.range.direction

    @property
    def right(self) -> int:
        """Rightmost index of the array."""
        return self.range.right

    @property
    @abstractmethod
    def range(self) -> Range:
        """:class:`Range` of the indexes of the array."""

    @range.setter
    @abstractmethod
    def range(self, new_range: Range) -> None:
        """Set a new indexing scheme on the array.

        Must be the same size.
        """

    def __len__(self) -> int:
        return len(self.range)

    def __iter__(self) -> Iterator[T_co]:
        for i in self.range:
            yield self[i]

    def __reversed__(self) -> Iterator[T_co]:
        for i in reversed(self.range):
            yield self[i]

    def __contains__(self, item: object) -> bool:
        return any(v == item for v in self)

    @overload
    def __getitem__(self, item: int) -> T_co: ...

    @overload
    def __getitem__(self, item: slice) -> AbstractArray[T_co]: ...

    @abstractmethod
    def __getitem__(self, item: int | slice) -> T_co | AbstractArray[T_co]: ...

    def index(
        self,
        value: object,
        start: int | None = None,
        stop: int | None = None,
    ) -> int:
        """Find first occurrence of value.

        Args:
            value: Value to search for.
            start: Index to start search at. Clamped to the bounds of the array.
            stop: Index to stop search at. Clamped to the bounds of the array.

        Returns:
            Index of first occurrence of *value*.

        Raises:
            ValueError: If the value is not present.
        """
        for i in self._clamped_range(start, stop):
            if self[i] == value:
                return i
        raise ValueError(f"{value!r} not in array")

    def _clamped_range(self, start: int | None, stop: int | None) -> Range:
        """Return the part of :attr:`range` from *start* to *stop*, or a null range if there is none."""
        left = self.left if start is None else operator.index(start)
        right = self.right if stop is None else operator.index(stop)
        if self.direction == "to":
            return Range(max(left, self.left), "to", min(right, self.right))
        return Range(min(left, self.left), "downto", max(right, self.right))

    def count(self, value: object) -> int:
        """Return number of occurrences of value.

        Args:
            value: Value to search for.

        Returns:
            Number of occurrences of *value*.
        """
        count: int = 0
        for v in self:
            if v == value:
                count += 1
        return count


class AbstractMutableArray(AbstractArray[T]):
    """Abstract base class for mutating Array-like collections.

    See :class:`.AbstractArray` for more details.

    Additional abstract methods:

    * :meth:`!__setitem__`
    """

    @overload
    def __setitem__(self, item: int, value: T) -> None: ...

    @overload
    def __setitem__(self, item: slice, value: Iterable[T]) -> None: ...

    @abstractmethod
    def __setitem__(self, item: int | slice, value: T | Iterable[T]) -> None: ...
