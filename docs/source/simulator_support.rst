.. _simulator-support:

*****************
Simulator Support
*****************

This page lists the simulators that cocotb can be used with
and documents specifics, limitations, workarounds etc.

In general, cocotb can be used with any simulator supporting the industry-standard VPI, VHPI or FLI interfaces.
However, in practice simulators exhibit small differences in behavior that cocotb mostly takes care of.

If a simulator you would like to use with cocotb is not listed on this page,
see :ref:`sim-other`.


.. _sim-icarus:

Icarus Verilog
==============

.. note::

    **cocotb supports Icarus 11.0+.**

In order to use this simulator, set :make:var:`SIM` to ``icarus``:

.. code-block:: bash

    make SIM=icarus
    # or
    SIM=icarus [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Icarus`.

.. note::

    A working installation of `Icarus Verilog <https://github.com/steveicarus/iverilog>`_ is required.
    You can find installation instructions `in the Icarus Verilog Installation Guide <https://iverilog.fandom.com/wiki/Installation_Guide>`_.

.. _sim-icarus-waveforms:

Waveforms
---------

Icarus Verilog can produce waveform traces in the FST format.
FST traces are much smaller and more efficient to write than VCD.
They can be viewed with GTKWave or with `Surfer <https://surfer-project.org/>`_.

To enable FST tracing, set :make:var:`WAVES` to ``1``.

.. code-block:: bash

    make SIM=icarus WAVES=1

By default, the wave file will be named ``<hdl_toplevel>.fst``. Unlike other simulators, it will be placed in the build directory, rather than the test directory.

To redirect the wave file to a different location, use the plusarg ``dumpfile_path`` when running the test.

.. _sim-icarus-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:icarus <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Aicarus>`_


.. _sim-verilator:

Verilator
=========

.. note::

    **cocotb supports Verilator 5.036+.**

In order to use this simulator, set :make:var:`SIM` to ``verilator``:

.. code-block:: bash

    make SIM=verilator
    # or
    SIM=verilator [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Verilator`.

.. note::

    A working installation of `Verilator <https://www.veripool.org/verilator/>`_ is required.
    You can find installation instructions `in the Verilator documentation <https://verilator.org/guide/latest/install.html>`_.

.. versionadded:: 1.3

.. versionchanged:: 1.5 Improved cocotb support and greatly improved performance when using a higher time precision.

.. versionchanged:: 2.0

    Reimplemented the Verilator evaluator loop used in cocotb tests.
    This allowed for better performance and behavior more consistent with event-based simulators.
    Additionally, added support for inertial writes,
    which noticeably improves performance.

Coverage
--------

To enable :term:`HDL` code coverage, add Verilator's coverage option(s) to the :make:var:`EXTRA_ARGS` make variable, for example:

 .. code-block:: make

    EXTRA_ARGS += --coverage

This will result in coverage data being written to :file:`coverage.dat`.

To enable per-instance coverage (equivalent to Verilator's ``--coverage-per-instance`` option in its own main), set :make:var:`VERILATOR_COVERAGE_PER_INSTANCE` to ``1``:

 .. code-block:: make

    VERILATOR_COVERAGE_PER_INSTANCE = 1

This passes ``--coverage-per-instance`` to the simulation executable at runtime and causes coverage data to be recorded separately for each instance of a module, rather than being merged across all instances.

.. _sim-verilator-waveforms:

Waveforms
---------

To get waveforms in VCD format, add Verilator's trace option(s) to the
:make:var:`EXTRA_ARGS` make variable, for example in a Makefile:

  .. code-block:: make

    EXTRA_ARGS += --trace --trace-structs

To set the same options on the command line, use ``EXTRA_ARGS="--trace --trace-structs" make ...``.
A VCD file named ``dump.vcd`` will be generated in the current directory.

Verilator can produce waveform traces in the FST format.
FST traces are much smaller and more efficient to write.
They can be viewed with GTKWave or with `Surfer <https://surfer-project.org/>`_.

To enable FST tracing, add ``--trace-fst`` to :make:var:`EXTRA_ARGS` as shown below.

  .. code-block:: make

    EXTRA_ARGS += --trace --trace-fst --trace-structs

The resulting file will be :file:`dump.fst` and can be opened by ``gtkwave dump.fst``.

Power Estimation
----------------

Verilator (versions 5.042 and higher) can generate SAIF activity files for use in power estimation.
These compact files do not record the state of signals over time, rather they record general switching statistics to calculate the amount of power dissipated by each signal.

To enable SAIF tracing, if using the Makefiles, add ``--trace-saif`` to :make:var:`EXTRA_ARGS` as shown below.

.. code-block:: make

    EXTRA_ARGS += --trace --trace-saif --trace-structs

If you are using the runner add ``--trace-saif`` to the ``build_args`` argument to :func:`.Runner.build`.

.. code-block:: python

    runner.build(
        build_args=["--trace", "--trace-saif", "--trace-structs"],
    )

The resulting file will be :file:`dump.saif` which can be processed by most synthesis tools.

.. note::

    For any given build, only one output format (VCD, FST, or SAIF) can be used.
    If both waveform tracing and activity tracing are needed, they should be done with different builds.

.. _sim-verilator-debugging:

Debugging
---------

Verilator can print detailed runtime debug output, such as evaluation steps and VPI calls.

To enable it when using the Makefiles, set :make:var:`VERILATOR_SIM_DEBUG` to ``1`` and start from a clean build:

.. code-block:: bash

    make SIM=verilator clean
    make SIM=verilator VERILATOR_SIM_DEBUG=1

If you are using the runner, define ``VL_DEBUG`` when building and pass ``--debug`` when running the test.

.. code-block:: python

    runner.build(
        build_args=["-CFLAGS", "-DVL_DEBUG"],
    )
    runner.test(
        test_args=["--debug"],
    )

The same build can be run without ``--debug`` to turn the debug output off.

.. versionadded:: 2.2
    The ``--debug`` runtime option.

.. _sim-verilator-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:verilator <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Averilator>`_


.. _sim-vcs:

Synopsys VCS
============

In order to use this simulator, set :make:var:`SIM` to ``vcs``:

.. code-block:: bash

    make SIM=vcs
    # or
    SIM=vcs [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Vcs`.

.. note::

    A working installation of the simulator itself is required.

cocotb currently only supports :term:`VPI` for Synopsys VCS, not :term:`VHPI`.

.. _sim-vcs-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:vcs <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Avcs>`_


.. _sim-aldec:
.. _sim-riviera:

Aldec Riviera-PRO
=================

In order to use this simulator, set :make:var:`SIM` to ``riviera``:

.. code-block:: bash

    make SIM=riviera
    # or
    SIM=riviera [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Riviera`.

.. note::

    A working installation of the simulator itself is required.

.. note::

   On Windows, do not install the C++ compiler, i.e. unselect it during the installation process of Riviera-PRO.
   (A workaround is to remove or rename the ``mingw`` directory located in the Riviera-PRO installation directory.)

.. deprecated:: 1.4

   Support for Riviera-PRO was previously available with ``SIM=aldec``.

.. envvar:: LICENSE_QUEUE

    Enable license queuing in Riviera-PRO,
    i.e. let the simulator wait for a license to become available when none is free.


    This variable is only used by the Makefile-based flow for Riviera-PRO;
    it is not supported by the :ref:`Python Runner <howto-python-runner>`.


.. _sim-aldec-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:riviera <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Ariviera>`_


.. _sim-activehdl:

Aldec Active-HDL
================

In order to use this simulator, set :make:var:`SIM` to ``activehdl``:

.. code-block:: bash

    make SIM=activehdl

This simulator is not currently supported in the :ref:`Python Runner <howto-python-runner>` flow.

.. note::

    A working installation of the simulator itself is required.

.. warning::

    cocotb does not work with some versions of Active-HDL (see :issue:`1494`).

    Known affected versions:

    - Aldec Active-HDL 10.4a
    - Aldec Active-HDL 10.5a

.. _sim-activehdl-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:activehdl <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Aactivehdl>`_


.. _sim-questa:

Mentor/Siemens EDA Questa
=========================

In order to use this simulator, set :make:var:`SIM` to ``questa``:

.. code-block:: bash

    make SIM=questa
    # or
    SIM=questa [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Questa`.

.. note::

    A working installation of the simulator itself is required.

cocotb implements two flows for Questa.
The most suitable flow is chosen based on the Questa version being used.

The newer **QIS/Qrun flow** uses the Questa Information System (QIS) together with the ``qrun`` command.
One of the most visible user-facing benefits of the ``qrun`` flow is the ability to automatically order VHDL sources.
The use of the QIS should reduce the overhead from accessing design internals at runtime and mandates the use of Visualizer as GUI.

The QIS/Qrun flow is chosen automatically if Questa 2025.2 or newer is detected.
Users can explicitly use the QIS/Qrun flow with :make:var:`SIM=questa-qisqrun <SIM>`.
If you are passing simulator-specific arguments to the Makefile, we recommend not relying on the automatic flow selection and instead explicitly selecting a flow by using either ``SIM=questa-qisqrun`` or ``SIM=questa-compat`` to ensure they are interpreted as expected.

When using the :ref:`Python Runner <howto-python-runner>`, the two flows are exposed as separate runners:
``get_runner("questa")`` selects the compat (vsim) flow (:class:`cocotb_tools.runner.Questa`),
and ``get_runner("questa-qisqrun")`` selects the QIS/Qrun flow (:class:`cocotb_tools.runner.QuestaQIS`).
The Python Runner does not auto-select between the two flows based on the Questa version.

The **compat flow** uses the commands ``vlog``, ``vopt`` and ``vsim`` to build and run the simulation, together with the ``+acc`` switch to enable design access for cocotb.

The compat flow is used for ModelSim and Questa older than 2025.2.
Users can explicitly use the compat flow with ``SIM=questa-compat``.

In order to start Questa with the graphical interface and for the simulator to remain active after the tests have completed, set :make:var:`GUI=1`.

Users of the QIS/Qrun flow can set ``GUI=livesim`` to open Visualizer during the simulation in Live Simulation mode (an alias for ``GUI=1``), or set ``GUI=postsim`` to open Visualizer after the simulation has ended (Post Simulation mode).

Starting with Questa 2022.3 and cocotb 1.7 users with VHDL toplevels can choose between two communication interfaces between Questa and cocotb: the proprietary FLI and VHPI.
For backwards-compatibility cocotb defaults to FLI.
Users can choose VHPI instead by setting the :envvar:`VHDL_GPI_INTERFACE` environment variable to ``vhpi`` before running cocotb.

For more information, see :ref:`sim-modelsim`.

.. _sim-questa-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:questa <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Aquesta>`_


.. _sim-modelsim:

Mentor/Siemens EDA ModelSim
===========================

In order to use this simulator, set :make:var:`SIM` to ``modelsim``:

.. code-block:: bash

    make SIM=modelsim

This simulator is not currently supported in the :ref:`Python Runner <howto-python-runner>` flow.

.. note::

    A working installation of the simulator itself is required.

Any ModelSim PE or ModelSim PE derivatives (like the ModelSim Microsemi, Intel, Lattice Editions) do not support the VHDL :term:`FLI` feature.
If you try to use them with :term:`FLI`, you will see a ``vsim-FLI-3155`` error:

.. code-block:: bash

    ** Error (suppressible): (vsim-FLI-3155) The FLI is not enabled in this version of ModelSim.

ModelSim DE and SE (and Questa, of course) support the :term:`FLI`.

In order to start ModelSim with the graphical interface and for the simulator to remain active after the tests have completed, set :make:var:`GUI=1 <GUI>`.

If you have previously launched a test without this setting, you might have to delete the :make:var:`SIM_BUILD` directory (``sim_build`` by default) to get the correct behavior.

.. _sim-modelsim-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:modelsim <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Amodelsim>`_


.. _sim-incisive:

Cadence Incisive
================

In order to use this simulator, set :make:var:`SIM` to ``ius``:

.. code-block:: bash

    make SIM=ius

This simulator is not currently supported in the :ref:`Python Runner <howto-python-runner>` flow.

.. note::

    A working installation of the simulator itself is required.

For more information, see :ref:`sim-xcelium`.

.. _sim-incisive-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:ius <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Aius>`_


.. _sim-xcelium:

Cadence Xcelium
===============

In order to use this simulator, set :make:var:`SIM` to ``xcelium``:

.. code-block:: bash

    make SIM=xcelium
    # or
    SIM=xcelium [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Xcelium`.

.. note::

    A working installation of the simulator itself is required.

The simulator automatically loads :term:`VPI` even when only :term:`VHPI` is requested.

Testing designs with VHDL toplevels is only supported with Xcelium 23.09.004 and newer.

.. _sim-xcelium-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:xcelium <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Axcelium>`_


.. _sim-ghdl:

GHDL
====

.. note::

    **cocotb supports GHDL 2.0+.**

In order to use this simulator, set :make:var:`SIM` to ``ghdl``:

.. code-block:: bash

    make SIM=ghdl
    # or
    SIM=ghdl [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Ghdl`.

.. note::

    A working installation of `GHDL <https://ghdl.github.io/ghdl/about.html>`_ is required.
    You can find installation instructions `in the GHDL documentation <https://ghdl.github.io/ghdl/getting.html>`_.

Noteworthy is that despite GHDL being a VHDL simulator, it implements the :term:`VPI` interface.
This prevents cocotb from accessing some VHDL-specific constructs, like 9-value signals.

To specify a VHDL architecture to simulate, set the ``ARCH`` make variable to the architecture name.

.. _sim-ghdl-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:ghdl <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Aghdl>`_


.. _sim-ghdl-waveforms:

Waveforms
---------

To get waveforms in VCD format, set the :make:var:`SIM_ARGS` option to ``--vcd=anyname.vcd``,
for example in a Makefile:

.. code-block:: make

    SIM_ARGS+=--vcd=anyname.vcd

The option can be set on the command line, as shown in the following example.

.. code-block:: bash

    SIM_ARGS=--vcd=anyname.vcd make SIM=ghdl

A VCD file named :file:`anyname.vcd` will be generated in the current directory.

:make:var:`SIM_ARGS` can also be used to pass command line arguments related to :ref:`other waveform formats supported by GHDL <ghdl:export_waves>`.


.. _sim-nvc:

NVC
===

.. note::

    NVC version **1.19.1** or later is required.

In order to use this simulator, set :make:var:`SIM` to ``nvc``:

.. code-block:: bash

    make SIM=nvc
    # or
    SIM=nvc [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.Nvc`.

As of NVC 1.20, Verilog sources can be used in designs with a VHDL toplevel.
A Verilog toplevel is not supported.

.. _sim-nvc-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:nvc <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Anvc>`_

Coverage
--------

To enable code coverage, add ``--cover`` to :make:var:`SIM_ARGS`, for example
in a Makefile:

.. code-block:: make

    SIM_ARGS += --cover

Specifying types of coverage is also supported.
For example, to collect statement and branch coverage:

.. code-block:: make

    SIM_ARGS += --cover=statement,branch

The ``covdb`` files will be placed in the :make:var:`TOPLEVEL_LIBRARY` subdirectory of :make:var:`SIM_BUILD`.
For instructions on how to specify coverage types and produce a report, refer to `NVC's code coverage documentation <https://www.nickg.me.uk/nvc/manual.html#CODE_COVERAGE>`_.

.. _sim-nvc-waveforms:

Waveforms
---------

To get waveforms in FST format, set the :make:var:`SIM_ARGS` option to ``--wave=anyname.fst``, for example in a Makefile:

.. code-block:: make

    SIM_ARGS += --wave=anyname.fst

:make:var:`SIM_ARGS` can also be used to set the waveform output to VCD by adding ``--format=vcd``.


.. _sim-cvc:

Tachyon DA CVC
==============

In order to use `Tachyon DA <http://www.tachyon-da.com/>`_'s `CVC <https://github.com/cambridgehackers/open-src-cvc>`_ simulator,
set :make:var:`SIM` to ``cvc``:

.. code-block:: bash

    make SIM=cvc

This simulator is not currently supported in the :ref:`Python Runner <howto-python-runner>` flow.

.. note::

    A working installation of the simulator itself is required.

Note that cocotb's makefile is using CVC's interpreted mode.

.. _sim-cvc-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:cvc <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Acvc>`_

.. _sim-dsim:

Siemens DSim
============

.. warning::

    DSim support for cocotb is experimental.
    Some features of cocotb may not work correctly or at all.
    At least DSim version 2025 is required.

In order to use this simulator, set :make:var:`SIM` to ``dsim``:

.. code-block:: bash

    make SIM=dsim
    # or
    SIM=dsim [...] pytest [...]

For simulator-specific limitations when running with the :ref:`Python Runner <howto-python-runner>` flow,
see :class:`cocotb_tools.runner.DSim`.

.. note::

    A working installation of `DSim <https://altair.com/dsim>`_ is required.
    You can install DSim simulator directly from `Altair Marketplace <https://altairone.com/Marketplace?tab=Info&app=dsim>`_ and find information regarding getting a free license.

.. _sim-dsim-waveforms:

Waveforms
---------

DSim can produce waveform traces in the VCD format.
They can be viewed with GTKWave or with `Surfer <https://surfer-project.org/>`_.

To enable VCD tracing, set :make:var:`WAVES` to ``1``.

.. code-block:: bash

    make SIM=dsim WAVES=1

.. _sim-dsim-issues:

Reported Issues for this Simulator
----------------------------------

* `All issues with label category:simulators:dsim <https://github.com/cocotb/cocotb/issues?q=is%3Aissue+-label%3Astatus%3Aduplicate+label%3Acategory%3Asimulators%3Adsim>`_

.. versionadded:: 2.0


.. _sim-other:

Other Simulators
================

cocotb rarely adds support for new simulators.
Every simulator listed on this page needs its own Makefile, Python runner, CI testing,
and workarounds for the ways its VPI, VHPI or FLI differs from the standard,
and that is a lot for the cocotb maintainers to take on.

A simulator that implements VPI, VHPI or FLI can still be used with cocotb.
Set :envvar:`GPI_IMPL` to the :term:`GPI Implementation Library` of the supported simulator
whose interface behaves most like it, using ``$(cocotb-config --gpi-impl SIMULATOR INTERFACE)``,
and set up the rest of the flow as described in :ref:`custom-flows`.
A Makefile or Python runner for the simulator can be maintained as a separate package.
Limited cocotb support for Vivado is provided by `cocotb-vivado <https://github.com/themperek/cocotb-vivado>`_.

If none of the existing GPI Implementation Libraries works with your simulator,
open an issue at the `cocotb GitHub issue tracker <https://github.com/cocotb/cocotb/issues>`_.
