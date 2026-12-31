# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
from __future__ import annotations

import copy
import pickle

import pytest

from cocotb.types import Logic, LogicArray, Range


def test_logic_array_str_construction():
    LogicArray("01XZ")
    assert LogicArray("1010", Range(0, "to", 3)) == LogicArray("1010")
    assert LogicArray("1010", 4) == LogicArray("1010")
    assert LogicArray("1010", range=Range(0, "to", 3)) == LogicArray("1010")

    with pytest.raises(ValueError):
        LogicArray("101010", Range(0, "to", 0))

    with pytest.raises(ValueError):
        LogicArray("5h7_@")

    assert LogicArray("1010_1101") == LogicArray("10101101")
    assert LogicArray("10_____10") == LogicArray("1010")
    assert LogicArray("_0_") == LogicArray("0")
    assert LogicArray("___") == LogicArray("")


def test_logic_array_iterable_construction():
    assert LogicArray([False, 1, "X", Logic("Z")]) == LogicArray("01XZ")
    assert LogicArray((1, 0, 1, 0), Range(0, "to", 3)) == LogicArray("1010")
    assert LogicArray((1, 0, 1, 0), 4) == LogicArray("1010")
    assert LogicArray((1, 0, 1, 0), range=Range(0, "to", 3)) == LogicArray("1010")

    def gen():
        yield True
        yield 0
        yield "X"
        yield Logic("Z")

    assert LogicArray(gen()) == LogicArray("10XZ")

    with pytest.raises(ValueError):
        LogicArray([1, 0, 1, 0], Range(1, "downto", 0))
    with pytest.raises(ValueError):
        LogicArray(["l", "o", "l"])
    with pytest.raises(TypeError):
        LogicArray([object()])


def test_logic_array_int_construction():
    with pytest.raises(TypeError):
        LogicArray(10)  # refuse temptation to guess

    assert LogicArray(10, Range(5, "downto", 0)) == LogicArray("001010")
    assert LogicArray(10, 6) == LogicArray("001010")
    assert LogicArray(10, range=Range(5, "downto", 0)) == LogicArray("001010")

    assert LogicArray(-2, Range(5, "downto", 0)) == LogicArray("111110")
    assert LogicArray(-2, 6) == LogicArray("111110")
    assert LogicArray(-2, range=Range(5, "downto", 0)) == LogicArray("111110")

    with pytest.raises(ValueError):
        LogicArray(10, Range(1, "to", 3))
    with pytest.raises(ValueError):
        LogicArray(-10, Range(3, "downto", 0))


def test_logic_array_copy_construction():
    l = LogicArray("01XZ", Range(3, "downto", 0))
    l2 = LogicArray(l)
    assert l2 == l
    assert l2.range == l.range
    l3 = LogicArray(l, Range(7, "downto", 4))
    assert l3 == l
    assert l3.range == Range(7, "downto", 4)
    l4 = LogicArray(l, 4)
    assert l4 == l
    assert l4.range == Range(3, "downto", 0)

    with pytest.raises(ValueError):
        LogicArray(l, Range(1, "to", 0))


def test_logic_array_bad_construction():
    with pytest.raises(TypeError):
        LogicArray(object())
    with pytest.raises(TypeError):
        LogicArray("1010", {})
    with pytest.raises(TypeError):
        LogicArray(range={})
    with pytest.raises(TypeError):
        LogicArray()


def test_logic_array_unsigned_conversion():
    with pytest.raises(TypeError):
        LogicArray.from_unsigned(10)  # refuse temptation to guess
    assert LogicArray.from_unsigned(10, Range(5, "downto", 0)) == LogicArray("001010")
    assert LogicArray.from_unsigned(10, 6) == LogicArray("001010")
    assert LogicArray.from_unsigned(10, range=Range(5, "downto", 0)) == LogicArray(
        "001010"
    )

    with pytest.raises(ValueError):
        LogicArray.from_unsigned(10, Range(1, "to", 3))
    with pytest.raises(ValueError):
        LogicArray.from_unsigned(10, 3)

    with pytest.raises(ValueError):
        LogicArray.from_unsigned(-10, Range(7, "downto", 0))

    with pytest.raises(TypeError):
        LogicArray.from_unsigned(object(), Range(3, "downto", 0))
    with pytest.raises(TypeError):
        LogicArray.from_unsigned(10, "lol")


def test_logic_array_signed_conversion():
    with pytest.raises(TypeError):
        LogicArray.from_signed(-2)  # refuse temptation to guess
    assert LogicArray.from_signed(-2, Range(5, "downto", 0)) == LogicArray("111110")
    assert LogicArray.from_signed(-2, 6) == LogicArray("111110")
    assert LogicArray.from_signed(-2, range=Range(5, "downto", 0)) == LogicArray(
        "111110"
    )

    with pytest.raises(ValueError):
        LogicArray.from_signed(-45, Range(1, "to", 3))
    with pytest.raises(ValueError):
        LogicArray.from_signed(-45, 3)

    with pytest.raises(TypeError):
        LogicArray.from_signed(object(), Range(3, "downto", 0))
    with pytest.raises(TypeError):
        LogicArray.from_signed(10, "lol")

    with pytest.raises(ValueError):
        LogicArray.from_signed(-9, 4)
    assert LogicArray.from_signed(-8, 4) == LogicArray("1000")
    assert LogicArray.from_signed(7, 4) == LogicArray("0111")
    with pytest.raises(ValueError):
        LogicArray.from_signed(8, 4)


def test_logic_array_bytes_conversion():
    assert LogicArray.from_bytes(b"12", byteorder="big") == LogicArray(
        "0011000100110010"
    )

    assert LogicArray.from_bytes(b"12", 16, byteorder="big") == LogicArray(
        "0011000100110010"
    )

    with pytest.raises(ValueError):
        LogicArray.from_bytes(b"12", 17, byteorder="big")
    with pytest.raises(ValueError):
        LogicArray.from_bytes(b"123", Range(6, "downto", 0), byteorder="big")
    with pytest.raises(ValueError):
        LogicArray.from_bytes(b"123", 10, byteorder="big")

    # b"1" would fit in a 7 bit LogicArray, but we do not guess if top bits are significant or not
    with pytest.raises(ValueError):
        LogicArray.from_bytes(b"1", Range(6, "downto", 0), byteorder="big")

    assert LogicArray("00101010").to_bytes(byteorder="big") == b"\x2a"


def test_logic_array_properties():
    assert LogicArray("01").is_resolvable
    assert not LogicArray("1X1").is_resolvable


def test_logic_array_properties_deprecated():
    with pytest.warns(DeprecationWarning):
        assert LogicArray("1010").integer == 10

    l = LogicArray("1100")
    with pytest.warns(DeprecationWarning):
        l.integer = 1
    assert l.to_unsigned() == 1
    with pytest.warns(DeprecationWarning), pytest.raises(ValueError):
        l.integer = 100
    with pytest.warns(DeprecationWarning), pytest.raises(ValueError):
        l.integer = -1

    with pytest.warns(DeprecationWarning):
        assert LogicArray("1010").signed_integer == -6

    l = LogicArray("1100")
    with pytest.warns(DeprecationWarning):
        l.signed_integer = 3
    assert l.to_signed() == 3
    with pytest.warns(DeprecationWarning):
        l.signed_integer = -1
    assert l.to_signed() == -1
    with pytest.warns(DeprecationWarning), pytest.raises(ValueError):
        l.signed_integer = 100
    with pytest.warns(DeprecationWarning), pytest.raises(ValueError):
        l.signed_integer = -10

    with pytest.warns(DeprecationWarning):
        assert LogicArray("1010").binstr == "1010"

    l = LogicArray("1010")
    with pytest.warns(DeprecationWarning):
        l.binstr = "0101"
    assert str(l) == "0101"

    with pytest.warns(DeprecationWarning):
        assert LogicArray("01000001" + "00101111").buff == b"\x41\x2f"

    l = LogicArray("0" * 16)
    with pytest.warns(DeprecationWarning):
        l.buff = b"\x41\x2f"
    assert l.to_bytes(byteorder="big") == b"\x41\x2f"
    with pytest.warns(DeprecationWarning), pytest.raises(ValueError):
        l.buff = b"\x41\x2f0123"
    with pytest.warns(DeprecationWarning), pytest.raises(ValueError):
        l.buff = b""


def test_logic_array_setattr():
    l = LogicArray("0000")
    l[1] = "X"
    assert l == LogicArray("00X0")
    with pytest.raises(TypeError):
        l[object()] = "X"


def test_logic_array_repr():
    l = LogicArray("1XX110")
    assert eval(repr(l)) == l


def test_logic_array_and():
    l = LogicArray("0011XZ")
    p = LogicArray("011010")
    assert (l & p) == LogicArray("0010X0")
    with pytest.raises(TypeError):
        l & object()
    with pytest.raises(TypeError):
        object() & l
    with pytest.raises(ValueError):
        LogicArray("") & LogicArray("01")


def test_logic_array_or():
    l = LogicArray("0011XZ")
    p = LogicArray("011010", Range(-9, "downto", -14))
    assert (l | p) == LogicArray("01111X")
    with pytest.raises(TypeError):
        l | object()
    with pytest.raises(TypeError):
        object() | l
    with pytest.raises(ValueError):
        LogicArray("") | LogicArray("01")


def test_logic_array_xor():
    l = LogicArray("0011XZ")
    p = LogicArray("011010")
    assert (l ^ p) == LogicArray("0101XX")
    with pytest.raises(TypeError):
        l ^ object()
    with pytest.raises(TypeError):
        object() ^ l
    with pytest.raises(ValueError):
        LogicArray("") ^ LogicArray("01")


def test_logic_array_invert():
    assert ~LogicArray("01XZ") == LogicArray("10XX")


def test_logic_array_literal_casts():
    assert str(LogicArray("UX01ZWLH-")) == "UX01ZWLH-"
    assert int(LogicArray("0101010")) == 0b0101010


def test_logic_array_index_casts():
    assert bin(LogicArray("000101")) == "0b101"
    assert hex(LogicArray("01111010")) == "0x7a"
    with pytest.raises(ValueError):
        bin(LogicArray("X010"))


def test_equality():
    # fmt: off
    # cross product of all impls
    assert LogicArray("0101", Range(0, 'to', 3)) == LogicArray("0101", Range(0, 'to', 3))
    assert LogicArray("0101", Range(0, 'to', 3)) == LogicArray(0b0101, Range(0, 'to', 3))
    assert LogicArray("0101", Range(0, 'to', 3)) == LogicArray([0, 1, 0, 1], Range(0, 'to', 3))
    assert LogicArray(0b0101, Range(0, 'to', 3)) == LogicArray("0101", Range(0, 'to', 3))
    assert LogicArray(0b0101, Range(0, 'to', 3)) == LogicArray(0b0101, Range(0, 'to', 3))
    assert LogicArray(0b0101, Range(0, 'to', 3)) == LogicArray([0, 1, 0, 1], Range(0, 'to', 3))
    assert LogicArray([0, 1, 0, 1], Range(0, 'to', 3)) == LogicArray("0101", Range(0, 'to', 3))
    assert LogicArray([0, 1, 0, 1], Range(0, 'to', 3)) == LogicArray(0b0101, Range(0, 'to', 3))
    assert LogicArray([0, 1, 0, 1], Range(0, 'to', 3)) == LogicArray([0, 1, 0, 1], Range(0, 'to', 3))
    assert LogicArray("0101", Range(0, 'to', 3)) == LogicArray("0101", Range(7, 'downto', 4)) # equality works regardless of range
    assert LogicArray("0101", Range(0, 'to', 3)) != LogicArray("1010", Range(0, 'to', 3))  # wrong value same lengths
    assert LogicArray("0101", Range(0, 'to', 3)) != LogicArray("010101")  # different lengths
    # fmt: on
    assert LogicArray("0101") == "0101"
    assert LogicArray("0101") == [0, 1, 0, 1]
    assert LogicArray("0101") == 0b0101
    assert LogicArray("XXXX") != 1
    assert LogicArray("0101") != object()
    assert LogicArray("0101") != "lol"
    assert LogicArray("0101") != 123
    assert LogicArray("0101") != [7, "f", dict]
    assert LogicArray("0101") != [object()]
    assert LogicArray("1111") == -1
    assert LogicArray("1111") == 15
    assert LogicArray("0111") != -6


def test_equality_weak_values_after_int_conversion():
    # Converting to int resolves L and H, but equality between LogicArrays doesn't.
    a = LogicArray("L1")
    assert a.to_unsigned() == 1
    assert a == 1
    assert a != LogicArray(1, 2)
    assert a != LogicArray.from_unsigned(1, 2)
    assert a == LogicArray("L1")
    b = LogicArray(["H", "0"])
    assert b.to_signed() == -2
    assert b != LogicArray(0b10, 2)


def test_repr_eval():
    r = LogicArray("X01Z")
    assert eval(repr(r)) == r


def test_iter():
    val = [Logic(0), Logic(1), Logic("X"), Logic("Z")]
    assert all(isinstance(v, Logic) for v in val)
    a = LogicArray(val)
    assert list(a) == val


def test_reversed():
    val = [Logic(0), Logic(1), Logic("X"), Logic("Z")]
    a = LogicArray(val)
    assert list(reversed(a)) == list(reversed(val))


def test_contains():
    a = LogicArray("01XZ")
    assert Logic("X") in a
    assert Logic("U") not in a


def test_index():
    r = LogicArray("0001101", Range(7, "downto", 1))
    assert r.index(Logic("1")) == 4
    assert r.index(Logic("1"), 2, 0) == 1
    assert r.index(Logic("1"), 10, 1) == 4
    with pytest.raises(ValueError):
        r.index(Logic("X"), 2, 0)
    with pytest.raises(ValueError):
        r.index(Logic("1"), 10, 8)
    with pytest.raises(ValueError):
        r.index(Logic("1"), 0, -2)
    with pytest.raises(ValueError):
        r.index(object())


def test_count():
    assert LogicArray("011X1Z").count(Logic("1")) == 3


def test_indexing():
    a = LogicArray("0101", Range(8, "to", 11))
    assert a[8] == "0"
    with pytest.raises(IndexError):
        a[0]
    a[11] = "X"
    assert a[11] == "X"

    b = LogicArray("Z01X", Range(10, "downto", 7))
    assert b[8] == 1
    with pytest.raises(IndexError):
        b[-2]
    b[8] = 0
    assert b[8] == 0


def test_bad_indexing():
    with pytest.raises(TypeError):
        LogicArray("01XZ")[[]]
    with pytest.raises(TypeError):
        LogicArray("1010")[object()] = 9


def test_slicing():
    a = LogicArray("0110XXUU")
    b = a[5:1]
    assert b.left == 5
    assert b.right == 1
    assert b == LogicArray("10XXU")
    a[3:0] = "ZZZZ"
    assert a == LogicArray("0110ZZZZ")
    a[7:4] = 0b1010
    assert a == LogicArray("1010ZZZZ")


def test_slicing_infered_start_stop():
    a = LogicArray("XXXX")
    assert a[:] == a
    a[:] = "1010"
    assert a == 0b1010


def test_dont_specify_step():
    with pytest.raises(IndexError):
        LogicArray("1010")[::1]
    with pytest.raises(IndexError):
        LogicArray("1010")[1:2:1] = [1, 2]


def test_slice_clamping():
    a = LogicArray("1010", Range(10, "downto", 7))
    assert a[100:-10] == a
    assert a[100:-10].range == a.range
    assert a[8:0] == LogicArray("10")
    assert a[8:0].range == Range(8, "downto", 7)
    a[100:9] = "01"
    assert a == LogicArray("0110")
    a[8:0] = 0b01
    assert a == LogicArray("0101")
    with pytest.raises(ValueError):
        a[8:0] = "111"
    with pytest.raises(ValueError):
        a[8:0] = 0b111


def test_null_slice():
    a = LogicArray("1010", Range(10, "downto", 7))
    for null in (a[7:9], a[20:15], a[5:0]):
        assert len(null) == 0
        assert null.direction == "downto"
    assert a[7:9].range == Range(7, "downto", 9)
    a[9:10] = ""
    assert a == LogicArray("1010")
    with pytest.raises(ValueError):
        a[9:10] = "01"

    null_arr = LogicArray("", Range(0, "downto", 1))
    assert null_arr[:] == null_arr
    assert null_arr[5:0] == null_arr


def test_set_slice_wrong_length():
    a = LogicArray("XXXXXX")
    with pytest.raises(ValueError):
        a[4:2] = "0000000000000"


def test_slice_correct_infered():
    a = LogicArray("1111")
    b = a[:3]
    assert b.right == 3


def test_changing_range():
    a = LogicArray("X01Z")
    a.range = Range(3, "downto", 0)
    assert a.range == Range(3, "downto", 0)
    with pytest.raises(TypeError):
        a.range = range(10)
    with pytest.raises(ValueError):
        a.range = Range(7, "downto", 0)


def test_null_vector():
    null_range = Range(-1, "downto", 0)
    assert len(null_range) == 0

    # test construction doesn't fail
    LogicArray("")
    LogicArray("", null_range)
    LogicArray([])
    LogicArray([], null_range)
    with pytest.raises(ValueError):
        LogicArray(0, null_range)
    with pytest.raises(ValueError):
        LogicArray.from_unsigned(0, null_range)
    with pytest.raises(ValueError):
        LogicArray.from_signed(0, null_range)

    null_vector = LogicArray("")

    # test attributes
    assert len(null_vector) == 0
    assert list(null_vector) == []
    assert str(null_vector) == ""
    with pytest.raises(ValueError):
        int(null_vector)
    with pytest.raises(ValueError):
        null_vector.to_signed()
    with pytest.raises(ValueError):
        null_vector.to_unsigned()

    # test comparison
    assert null_vector == LogicArray("")
    assert null_vector == LogicArray("", null_range)
    assert null_vector == LogicArray([])
    assert null_vector == LogicArray([], null_range)
    assert null_vector != 0
    assert null_vector != 1
    assert null_vector != -1
    assert null_vector == ""
    assert null_vector == []


def test_bool_cast():
    assert not LogicArray("0000")
    assert LogicArray("0100")
    with pytest.raises(ValueError):
        bool(LogicArray("XZ01"))


@pytest.mark.parametrize("value", ["-", "-0", "-1", "-H", "-101", "1-1", "0-"])
def test_dont_care_is_not_a_sign(value: str) -> None:
    """A "don't care" ``-`` is a logic value, never a minus sign, so it can't be converted to int."""
    array = LogicArray(value)
    assert not array.is_resolvable
    with pytest.raises(ValueError):
        array.to_unsigned()
    with pytest.raises(ValueError):
        array.to_signed()
    with pytest.raises(ValueError):
        int(array)
    with pytest.raises(ValueError):
        bool(array)
    with pytest.raises(ValueError):
        array.to_bytes(byteorder="big")
    # Comparing to an int must not accidentally succeed.
    assert array != 0
    assert array != 1
    assert array != -1


def test_resolve():
    assert LogicArray("UX01ZWLH-").resolve("weak") == LogicArray("UX01ZX01-")
    assert LogicArray("UX01ZWLH-").resolve("zeros") == LogicArray("000100010")
    assert LogicArray("UX01ZWLH-").resolve("ones") == LogicArray("110111011")
    assert LogicArray("01LH").resolve("random") == LogicArray("0101")
    array = LogicArray("UXZW-").resolve("random")
    assert all(elem in (Logic("0"), Logic("1")) for elem in array)


def test_copy() -> None:
    l = LogicArray("X01Z", Range(-2, "to", 1))

    with pytest.raises(NotImplementedError):
        copy.copy(l)

    d = copy.deepcopy(l)
    assert l == d
    assert l.range == d.range


def test_pickle() -> None:
    m = LogicArray("0101")
    m[0] = "X"
    for l in (
        LogicArray(
            [Logic("X"), Logic("0"), Logic("1"), Logic("Z")], Range(-2, "to", 1)
        ),
        LogicArray("01XZ"),
        LogicArray(5, 8),
        LogicArray("0101XZ10")[5:2],
        m,
    ):
        p = pickle.loads(pickle.dumps(l))
        assert p == l
        assert p.range == l.range


def test_format():
    l = LogicArray("01XZ")
    assert f"{l}" == "01XZ"
    assert f"{l!s}" == "01XZ"
    assert f"{l!r}" == "LogicArray('01XZ', Range(3, 'downto', 0))"
    with pytest.raises(ValueError):
        f"{l:d}"
    with pytest.raises(ValueError):
        f"{l:b}"
    with pytest.raises(ValueError):
        f"{l:x}"
    with pytest.raises(ValueError):
        f"{l:X}"
    with pytest.raises(ValueError):
        f"{l:o}"

    l = LogicArray("1010")
    assert f"{l:d}" == "10"
    assert f"{l:b}" == "1010"
    assert f"{l:x}" == "a"
    assert f"{l:X}" == "A"
    assert f"{l:o}" == "12"

    with pytest.raises(ValueError):
        f"{l:Q}"

    l = LogicArray("00001101001")
    assert f"{l:#_b}" == "0b000_0110_1001"
    assert f"{l:#x}" == "0x069"
    assert f"{l:#_X}" == "0X069"
    assert f"{l:#_o}" == "0o0151"
    assert f"{l:#,d}" == "0d0,105"

    # Padded to the number of digits of the largest value, with or without "#".
    l = LogicArray.from_unsigned(5, 32)
    assert f"{l:d}" == "0000000005"
    assert f"{l:#d}" == "0d0000000005"
    assert f"{l:_d}" == "0_000_000_005"
    assert f"{l:o}" == "00000000005"
    assert f"{l:#_o}" == "0o000_0000_0005"
    l = LogicArray("0000")
    assert f"{l:d}" == "00"
    assert f"{l:#d}" == "0d00"
    # The width is computed without converting 2**20000 - 1 to a string.
    assert f"{LogicArray.from_unsigned(5, 20000):d}" == "5".rjust(6021, "0")


def test_from_signed_wrap():
    assert LogicArray.from_signed(-1, 4, on_overflow="wrap") == LogicArray("1111")
    assert LogicArray.from_signed(-8, 4, on_overflow="wrap") == LogicArray("1000")
    assert LogicArray.from_signed(-9, 4, on_overflow="wrap") == LogicArray("0111")
    assert LogicArray.from_signed(7, 4, on_overflow="wrap") == LogicArray("0111")
    assert LogicArray.from_signed(8, 4, on_overflow="wrap") == LogicArray("1000")
    assert LogicArray.from_signed(15, 4, on_overflow="wrap") == LogicArray("1111")
    assert LogicArray.from_signed(16, 4, on_overflow="wrap") == LogicArray("0000")
    with pytest.raises(ValueError):
        LogicArray.from_signed(-45, 4, on_overflow="6789")


def test_from_unsigned_wrap():
    with pytest.raises(ValueError):
        LogicArray.from_unsigned(-1, 4)
    with pytest.raises(ValueError):
        LogicArray.from_unsigned(-9, 4)
    assert LogicArray.from_unsigned(15, 4, on_overflow="wrap") == LogicArray("1111")
    assert LogicArray.from_unsigned(16, 4, on_overflow="wrap") == LogicArray("0000")
    assert LogicArray.from_unsigned(20, 4, on_overflow="wrap") == LogicArray("0100")
    with pytest.raises(ValueError):
        LogicArray.from_unsigned(10, 4, on_overflow="6789")


def test_from_handle_int_and_range_parity():
    for width in (1, 32, 33, 64, 65, 100, 512, 1024):
        r = Range(width - 1, "downto", 0)
        for val in (0, 1, (1 << width) - 1, (1 << (width - 1)) | 1):
            la_int = LogicArray._from_handle_int(val, r)
            la_str = LogicArray._from_handle(f"{val:0{width}b}", r)
            assert la_int.range == r
            assert la_str.range == r
            assert la_int.to_unsigned() == val
            assert int(la_int) == val
            assert la_int.to_signed() == la_str.to_signed()
            assert str(la_int) == str(la_str)
            assert la_int == la_str

    # 4-state X/Z handling via _from_handle with cached Range
    pat = "01XZ" * 16
    r64 = Range(63, "downto", 0)
    la_4s = LogicArray._from_handle(pat, r64)
    assert str(la_4s) == pat
    assert la_4s.range == r64
    assert not la_4s.is_resolvable
    with pytest.raises(ValueError):
        la_4s.to_unsigned()
    with pytest.raises(ValueError):
        la_4s.to_signed()
    with pytest.raises(ValueError):
        int(la_4s)
