*************
More Examples
*************

.. note::

    Make sure to use the example code from the tag that matches the version of cocotb installed
    in your environment.

Adder
=====

The directory :file:`examples/adder/` contains an ``adder`` :term:`RTL` in both Verilog and VHDL,
an ``adder_model`` implemented in Python,
and the cocotb testbench with two defined tests — a simple :func:`adder_basic_test` and
a slightly more advanced :func:`adder_randomised_test`.

Memory Model
============

The directory :file:`examples/memory_model/` contains ``mem_sum``, a small Verilog :term:`RTL`
which reads numbers from a memory and writes their sum back.
There is no :term:`HDL` for the memory; the testbench uses a ``MemoryModel`` class written in Python in its place.
The model raises an error if the RTL reads an address that was never written.
