# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
"""
Tests relating to cocotb.queue.Queue, cocotb.queue.LifoQueue, cocotb.queue.PriorityQueue
"""

from __future__ import annotations

import pytest

import cocotb
from cocotb.queue import LifoQueue, PriorityQueue, Queue, QueueEmpty, QueueFull
from cocotb.triggers import NullTrigger, Timer, gather


@cocotb.test
@cocotb.parametrize(queue_type=[Queue, PriorityQueue, LifoQueue])
async def run_queue_nonblocking_test(dut, queue_type):
    QUEUE_SIZE = 10

    q = queue_type(maxsize=QUEUE_SIZE)

    # queue empty
    assert q.maxsize == QUEUE_SIZE
    assert q.qsize() == 0
    assert q.empty()
    assert not q.full()

    # put one item
    q.put_nowait(0)

    assert q.qsize() == 1
    assert not q.empty()
    assert not q.full()

    # fill queue
    if queue_type is PriorityQueue:
        for k in range(QUEUE_SIZE - 1, 0, -1):
            q.put_nowait(k)
    else:
        for k in range(1, QUEUE_SIZE):
            q.put_nowait(k)

    assert q.qsize() == QUEUE_SIZE
    assert not q.empty()
    assert q.full()

    # overflow
    with pytest.raises(QueueFull):
        q.put_nowait(100)

    # check queue contents
    if queue_type is LifoQueue:
        for k in range(QUEUE_SIZE - 1, -1, -1):
            assert q.get_nowait() == k
    else:
        for k in range(QUEUE_SIZE):
            assert q.get_nowait() == k

    assert q.qsize() == 0
    assert q.empty()
    assert not q.full()

    # underflow
    with pytest.raises(QueueEmpty):
        q.get_nowait()


@cocotb.test()
async def test_queue_contention(dut):
    NUM_PUTTERS = 20
    QUEUE_SIZE = 10

    q = Queue(maxsize=QUEUE_SIZE)

    async def putter(lst, item):
        await q.put(item)
        lst.append(item)

    async def getter(lst, item):
        assert item == await q.get()
        lst.append(item)

    coro_list = []
    putter_list = []
    getter_list = []

    # test put contention
    coro_list.extend(
        cocotb.start_soon(putter(putter_list, k)) for k in range(NUM_PUTTERS)
    )
    await NullTrigger()

    assert q.qsize() == QUEUE_SIZE

    # test killed putter
    coro = cocotb.start_soon(putter(putter_list, 100))
    coro.cancel()
    coro_list.append(cocotb.start_soon(putter(putter_list, 101)))

    coro_list.extend(
        cocotb.start_soon(getter(getter_list, k)) for k in range(NUM_PUTTERS)
    )

    coro_list.append(cocotb.start_soon(getter(getter_list, 101)))

    await gather(*coro_list)

    assert putter_list == [*range(NUM_PUTTERS), 101]
    assert getter_list == [*range(NUM_PUTTERS), 101]

    assert q.qsize() == 0

    coro_list = []
    putter_list = []
    getter_list = []

    # test get contention
    for k in range(NUM_PUTTERS):
        coro_list.append(cocotb.start_soon(getter(getter_list, k)))

    # test killed getter
    coro2 = cocotb.start_soon(getter(getter_list, 100))
    coro2.cancel()
    coro_list.append(cocotb.start_soon(getter(getter_list, 101)))

    for k in range(NUM_PUTTERS):
        coro_list.append(cocotb.start_soon(putter(putter_list, k)))

    coro_list.append(cocotb.start_soon(putter(putter_list, 101)))

    await gather(*coro_list)

    assert putter_list == [*range(NUM_PUTTERS), 101]
    assert getter_list == [*range(NUM_PUTTERS), 101]

    assert q.qsize() == 0


@cocotb.test
@cocotb.parametrize(cancel_before_wakeup=[True, False])
async def test_cancelled_getter_passes_wakeup(_, cancel_before_wakeup: bool) -> None:
    q = Queue[int]()
    first = cocotb.start_soon(q.get())
    await Timer(1, "step")
    second = cocotb.start_soon(q.get())
    await Timer(1, "step")

    if cancel_before_wakeup:
        first.cancel()
        q.put_nowait(1)
    else:
        q.put_nowait(1)
        first.cancel()

    await Timer(1, "step")
    assert first.cancelled()
    assert second.result() == 1
    assert q.empty()


@cocotb.test
@cocotb.parametrize(kill=[False, True])
async def test_interrupted_getter_keeps_order(_, kill: bool) -> None:
    q = Queue[int]()
    getters = [cocotb.start_soon(q.get()) for _ in range(4)]
    await Timer(1, "step")

    q.put_nowait(0)
    q.put_nowait(1)
    assert q.get_nowait() == 0
    if kill:
        with pytest.deprecated_call():
            getters[0].kill()
    else:
        getters[0].cancel()
    await Timer(1, "step")
    assert getters[1].result() == 1

    q.put_nowait(2)
    await Timer(1, "step")
    assert getters[2].result() == 2
    assert not getters[3].done()


@cocotb.test
async def test_getter_keeps_order_when_queue_drained(_) -> None:
    q = Queue[int]()
    first = cocotb.start_soon(q.get())
    second = cocotb.start_soon(q.get())
    await Timer(1, "step")

    q.put_nowait(0)
    assert q.get_nowait() == 0
    await Timer(1, "step")

    q.put_nowait(1)
    q.put_nowait(2)
    await Timer(1, "step")
    assert first.result() == 1
    assert second.result() == 2


@cocotb.test
@cocotb.parametrize(cancel_before_wakeup=[True, False])
async def test_cancelled_putter_passes_wakeup(_, cancel_before_wakeup: bool) -> None:
    q = Queue[int](maxsize=1)
    q.put_nowait(0)
    first = cocotb.start_soon(q.put(1))
    await Timer(1, "step")
    second = cocotb.start_soon(q.put(2))
    await Timer(1, "step")

    if cancel_before_wakeup:
        first.cancel()
        q.get_nowait()
    else:
        q.get_nowait()
        first.cancel()

    await Timer(1, "step")
    assert first.cancelled()
    assert second.done()
    assert q.get_nowait() == 2


@cocotb.test
@cocotb.parametrize(kill=[False, True])
async def test_interrupted_putter_keeps_order(_, kill: bool) -> None:
    q = Queue[int](maxsize=2)
    q.put_nowait(-2)
    q.put_nowait(-1)
    putters = [cocotb.start_soon(q.put(item)) for item in range(4)]
    await Timer(1, "step")

    assert q.get_nowait() == -2
    assert q.get_nowait() == -1
    q.put_nowait(-1)
    if kill:
        with pytest.deprecated_call():
            putters[0].kill()
    else:
        putters[0].cancel()
    await Timer(1, "step")
    assert putters[1].result() is None

    assert q.get_nowait() == -1
    await Timer(1, "step")
    assert putters[2].result() is None
    assert not putters[3].done()
    assert q.get_nowait() == 1
    assert q.get_nowait() == 2


@cocotb.test
async def test_putter_keeps_order_when_queue_refilled(_) -> None:
    q = Queue[int](maxsize=2)
    q.put_nowait(0)
    q.put_nowait(1)
    cocotb.start_soon(q.put(2))
    cocotb.start_soon(q.put(3))
    await Timer(1, "step")

    assert q.get_nowait() == 0
    q.put_nowait(0)
    await Timer(1, "step")

    assert q.get_nowait() == 1
    assert q.get_nowait() == 0
    await Timer(1, "step")
    assert q.get_nowait() == 2
    assert q.get_nowait() == 3


@cocotb.test
async def test_idle_queues_drop_cancelled_waiters(_) -> None:
    empty_queue = Queue[int]()
    full_queue = Queue[int](maxsize=1)
    full_queue.put_nowait(1)
    getter = cocotb.start_soon(empty_queue.get())
    putter = cocotb.start_soon(full_queue.put(2))
    await Timer(1, "step")

    getter.cancel()
    putter.cancel()
    await Timer(1, "step")
    assert not empty_queue._getters
    assert not full_queue._putters


@cocotb.test()
async def test_fair_scheduling(dut):
    NUM_PUTTERS = 10
    NUM_PUTS = 10

    q = Queue(maxsize=1)

    async def putter(i):
        for _ in range(NUM_PUTS):
            await q.put(i)

    # fill queue to force contention
    q.put_nowait(None)

    # create NUM_PUTTER contending putters
    putters = [cocotb.start_soon(putter(i)) for i in range(NUM_PUTTERS)]
    await NullTrigger()

    # remove value that forced contention
    assert q.get_nowait() is None, "Popped unexpected value"

    # test fair scheduling by ensuring that each putter is serviced for its first
    # write before the second write on any putter is serviced.
    for _ in range(NUM_PUTS):
        remaining = set(range(NUM_PUTTERS))
        for _ in range(NUM_PUTTERS):
            v = await q.get()
            assert v in remaining, "Unfair scheduling occurred"
            remaining.remove(v)

    assert all(p.done() for p in putters), "Not all putters finished?"


@cocotb.test
@cocotb.parametrize(queue_type=[Queue, PriorityQueue, LifoQueue])
async def run_queue_blocking_test(dut, queue_type):
    NUM_PUTTERS = 20
    QUEUE_SIZE = 10

    q = queue_type(maxsize=QUEUE_SIZE)
    ref_q = queue_type()

    async def putter(lst, item):
        await q.put(item)
        ref_q.put_nowait(item)
        lst.append(item)

    async def getter(lst, num):
        item = await q.get()
        assert ref_q.get_nowait() == item
        lst.append(num)

    coro_list = []
    putter_list = []
    getter_list = []

    # test put contention
    coro_list.extend(
        cocotb.start_soon(putter(putter_list, k)) for k in range(NUM_PUTTERS)
    )
    await NullTrigger()

    assert q.qsize() == QUEUE_SIZE

    coro_list.extend(
        cocotb.start_soon(getter(getter_list, k)) for k in range(NUM_PUTTERS)
    )
    await NullTrigger()

    await gather(*coro_list)

    assert putter_list == list(range(NUM_PUTTERS))
    assert getter_list == list(range(NUM_PUTTERS))

    assert q.qsize() == 0
    assert ref_q.qsize() == 0

    coro_list = []
    putter_list = []
    getter_list = []

    # test get contention
    for k in range(NUM_PUTTERS):
        coro_list.append(cocotb.start_soon(getter(getter_list, k)))
    await NullTrigger()

    for k in range(NUM_PUTTERS):
        coro_list.append(cocotb.start_soon(putter(putter_list, k)))
    await NullTrigger()

    await gather(*coro_list)

    assert putter_list == list(range(NUM_PUTTERS))
    assert getter_list == list(range(NUM_PUTTERS))

    assert q.qsize() == 0
    assert ref_q.qsize() == 0


@cocotb.test()
async def test_str_and_repr(_):
    q = Queue[int](maxsize=1)

    q.put_nowait(0)
    cocotb.start_soon(q.put(1))
    await NullTrigger()

    s = repr(q)
    assert "maxsize" in s
    assert "_queue" in s
    assert "_putters" in s
    assert str(q)[:-1] in s

    assert q.get_nowait() == 0
    # There's now room in the queue and putter has been signalled to wake up
    await NullTrigger()

    # putter has put into queue
    s = repr(q)
    assert "_queue" in s
    assert "_putters" not in s

    assert q.get_nowait() == 1
    getter = cocotb.start_soon(q.get())
    await NullTrigger()

    s = repr(q)
    assert "_putters" not in s
    assert "_getters" in s
    assert str(q)[:-1] in s

    cocotb.start_soon(q.put(2))

    await getter

    s = repr(q)
    assert "_getters" not in s
    assert str(q)[:-1] in s
