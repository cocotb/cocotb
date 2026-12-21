# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause
"""
Tests for synchronization primitives like Lock and Event
"""

from __future__ import annotations

import random
import re
from asyncio import CancelledError
from typing import Any

import pytest
from common import assert_takes

import cocotb
from cocotb._base_triggers import Trigger, _InternalEvent
from cocotb.task import Task
from cocotb.triggers import (
    Event,
    Lock,
    NullTrigger,
    ReadOnly,
    Timer,
    with_timeout,
)


@cocotb.test()
async def test_trigger_lock(dut):
    """
    Simple test that checks to see if context management is kept. The
    resource value is checked at certain points if it equals the expected
    amount, which is easily predictable if the context management is working.
    """
    resource = 0
    lock = Lock()

    async def co():
        nonlocal resource
        await Timer(10, "ns")
        async with lock:
            for _ in range(4):
                await Timer(10, "ns")
                resource += 1

    cocotb.start_soon(co())
    async with lock:
        for _ in range(4):
            resource += 1
            await Timer(10, "ns")
    assert resource == 4
    await Timer(10, "ns")
    async with lock:
        assert resource == 8


@cocotb.test(timeout_time=100, timeout_unit="ns")
async def test_except_lock(dut):
    """
    Checks to see if exceptions cause the lock to be
    released.
    """
    lock = Lock()
    try:
        async with lock:
            raise RuntimeError()
    except RuntimeError:
        pass
    async with lock:
        pass


@cocotb.test()
async def test_lock_release_without_acquire(_):
    """Test that Lock will error when released without first being acquired."""
    lock = Lock()
    with pytest.raises(RuntimeError):
        lock.release()


@cocotb.test()
async def test_lock_repr(dut):
    lock = Lock()

    assert re.match(r"<Lock \[0 waiting\] at \w+>", repr(lock))

    with pytest.warns(DeprecationWarning):
        lock = Lock(name="my_lock")

    async def task():
        async with lock:
            await Timer(2, "step")

    tasks = [cocotb.start_soon(task()) for _ in range(3)]

    assert not lock.locked()

    await Timer(1, "step")

    assert re.match(r"<Lock for my_lock \[2 waiting\] at \w+>", repr(lock))

    assert lock.locked()

    l = lock.acquire()

    assert re.match(
        r"<<Lock for my_lock \[2 waiting\] at \w+>\.acquire\(\) at \w+>", repr(l)
    )

    tasks[-1].cancel()
    await tasks[-1].complete
    assert re.match(r"<Lock for my_lock \[1 waiting\] at \w+>", repr(lock))

    await l
    lock.release()


@cocotb.test()
async def test_internalevent(dut):
    """Test _InternalEvent trigger."""
    e = _InternalEvent(lambda: "test parent")
    assert repr(e) == "test parent"

    async def set_internalevent():
        await Timer(1, unit="ns")
        e.set()

    # Test waiting more than once
    cocotb.start_soon(set_internalevent())
    with assert_takes(1, "ns"):
        await e
    assert e.is_set()
    await e

    # Test waiting after set
    e = _InternalEvent(None)
    assert not e.is_set()
    cocotb.start_soon(set_internalevent())
    await Timer(2, unit="ns")
    assert e.is_set()
    with assert_takes(0, "ns"):
        await e


@cocotb.test
async def test_Lock_fair_scheduling(_) -> None:
    """Ensure that Lock acquisition is given in FIFO order to ensure fair access."""

    # test config
    n_waiters = 500
    waiter_ns = 1
    average_kills = 50
    average_test_time = (n_waiters - average_kills) * waiter_ns
    average_killer_wakeup = average_test_time / average_kills

    last_scheduled: int = -1
    lock = Lock()

    async def waiter(n: int) -> None:
        # Ensure the waiter didn't hang due another waiter being killed.
        with assert_takes(waiter_ns * (n + 1), "ns", lambda a, e: a <= e):
            await lock.acquire()

        # Ensure acquisition is in order.
        nonlocal last_scheduled
        assert n > last_scheduled
        last_scheduled = n

        # Hold the Lock for some time to give a chance for other waiters to be cancelled.
        await Timer(waiter_ns, "ns")
        lock.release()

    tasks: list[Task[None]] = []

    for i in range(n_waiters):
        tasks.append(cocotb.start_soon(waiter(i)))
        # Run the waiter until it gets the acquire()
        await NullTrigger()

    # We cancel tasks randomly to ensure that doesn't effect acquisition order.
    while not all(t.done() for t in tasks):
        # Randomly kill a remaining waiter.
        tasks[random.randrange(last_scheduled, len(tasks))].cancel()
        # Wait some random time until killing another.
        await Timer(
            (random.random() * 2 * average_killer_wakeup), "ns", round_mode="ceil"
        )
        # So we don't depend upon the relative scheduling order of the waiter Timers and the above Timer.
        await ReadOnly()


@cocotb.test
@cocotb.parametrize(reuse_trigger=[True, False])
async def test_Lock_retry_keeps_place_in_line(_, reuse_trigger: bool) -> None:
    """The same waiter keeps its place even when another Task created the first trigger."""
    lock = Lock()
    first = lock.acquire()

    async def retrier() -> None:
        trigger = first
        for _ in range(2):
            with pytest.raises(CancelledError):
                await trigger
            retrier_task._uncancel()
            if not reuse_trigger:
                trigger = lock.acquire()
        await trigger

    await lock.acquire()
    retrier_task = cocotb.start_soon(retrier())
    await Timer(1, "step")
    other = cocotb.start_soon(lock.acquire())
    await Timer(1, "step")
    for _ in range(2):
        retrier_task.cancel()
        await Timer(1, "step")

    lock.release()
    await Timer(1, "step")
    assert retrier_task.done()
    assert not other.done()

    lock.release()
    await other
    lock.release()


@cocotb.test
@cocotb.parametrize(reuse_trigger=[True, False])
async def test_Lock_distinct_waiters_do_not_share_place(_, reuse_trigger: bool) -> None:
    """Waiters have separate places even when one Task creates all the triggers."""
    lock = Lock()
    await lock.acquire()

    trigger = lock.acquire()
    first = cocotb.start_soon(trigger)
    await Timer(1, "step")
    second = cocotb.start_soon(lock.acquire())
    await Timer(1, "step")
    first.cancel()
    await first.complete

    # The new waiter must queue behind the second waiter.
    third = cocotb.start_soon(trigger if reuse_trigger else lock.acquire())
    await Timer(1, "step")
    lock.release()
    await Timer(1, "step")
    assert second.done()
    assert not third.done()

    lock.release()
    await third
    lock.release()


@cocotb.test
async def test_Lock_reuse_after_release(_) -> None:
    """Reusing a successful acquisition must queue behind existing waiters."""
    lock = Lock()
    trigger = lock.acquire()
    await trigger

    async def waiter(started: Event) -> None:
        started.set()
        await lock.acquire()
        lock.release()

    first_started = Event()
    first = cocotb.start_soon(waiter(first_started))
    await first_started.wait()
    second_started = Event()
    second = cocotb.start_soon(waiter(second_started))
    await second_started.wait()

    # The first waiter gets the lock on release. Rejoin behind the second.
    lock.release()
    await trigger
    assert first.done()
    assert second.done()
    lock.release()
    assert not lock.locked()


@cocotb.test
async def test_Lock_forgets_finished_waiters(_) -> None:
    """Finished waiters must not accumulate while the lock is held."""
    lock = Lock()
    await lock.acquire()

    for _ in range(5):
        waiter = cocotb.start_soon(lock.acquire())
        await Timer(1, "step")
        waiter.cancel()
        await waiter.complete

    # The last waiter may remain until the next cancellation or release.
    assert len(lock._pending_primed) <= 1
    lock.release()
    assert not lock.locked()


@cocotb.test
@cocotb.xfail(raises=RuntimeError)
async def test_Lock_multiple_users_acquire_triggers(_) -> None:
    """Ensure that multiple Tasks using the same Lock.acquire() Triggers is not possible."""

    async def wait(trigger: Trigger) -> None:
        await trigger

    lock = Lock()
    acquire_trigger = lock.acquire()

    cocotb.start_soon(wait(acquire_trigger))
    cocotb.start_soon(wait(acquire_trigger))
    await Timer(1, "ns")


@cocotb.test
async def test_Event_multiple_task_share_trigger(_) -> None:
    """Test that multiple tasks aren't allowed to share an Event trigger."""

    async def waiter(trigger: Trigger) -> None:
        await trigger

    e = Event()
    e_trigger = e.wait()
    cocotb.start_soon(waiter(e_trigger))
    cocotb.start_soon(waiter(e_trigger))

    await Timer(1, "ns")


class MyEvent(Event):
    pass


@cocotb.test
async def test_Event_repr(_: Any) -> None:
    """Test that an Event and its wait() Trigger repr their own type."""
    e = Event()
    assert re.match(r"<Event at \w+>", repr(e))

    e = MyEvent()
    assert re.match(r"<MyEvent at \w+>", repr(e))
    w = e.wait()
    assert re.match(r"<<MyEvent at \w+>\.wait\(\) at \w+>", repr(w))


@cocotb.test
async def test_Event_wait_after_set(_: Any) -> None:
    """Test that getting the _Event Trigger, setting it, then awaiting the Trigger doesn't hang."""

    e = Event()
    trigger = e.wait()

    e.set()

    # Should not block
    await with_timeout(trigger, 1, "step")
