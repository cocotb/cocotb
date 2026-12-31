.. _api-pytest-plugin:

***********************
Pytest Plugin Reference
***********************

.. warning::
    The pytest plugin is under active development and the API **will** change in breaking ways over the next release or two.

    You can still use pytest with the :ref:`Python runners <runner-with-pytest>` for building designs and running simulations,
    and you can also still use pytest features in cocotb tests, such :func:`pytest.raises`, :func:`pytest.skip`, or pytest's assertion rewriting.

See :ref:`pytest-plugin` for a tutorial, how-to guides and an explanation of how the plugin works.
Load the plugin with ``-p cocotb_tools.pytest.plugin`` (see :ref:`pytest-plugin-enable`).


.. _api-pytest-plugin-fixtures:

Fixtures
========

.. module:: cocotb_tools.pytest.plugin

Fixtures provided by the plugin.

.. autofixture:: dut

.. autofixture:: runner


.. _api-pytest-plugin-dut-fixture:

DUT Fixture
===========

.. module:: cocotb_tools.pytest.fixtures

A *DUT fixture* is your own fixture, decorated with :deco:`~cocotb_tools.pytest.fixtures.dut`.
It builds the HDL design and returns how to run the simulation.
Every cocotb test that requests the DUT fixture is run by the *cocotb runner* created for it.
One cocotb runner is created per DUT fixture and scope, for example one per Python module for ``scope="module"``.

The returned value can be:

* a :class:`~cocotb_tools.pytest.runner.FixtureRunner` or any other callable, which is called,
* a string, which is run as a shell command,
* a sequence of arguments, which is run as a command.

If no fixture is decorated with :deco:`~cocotb_tools.pytest.fixtures.dut`,
the first fixture requested by the cocotb test is used.
In cocotb tests (inside the simulator) the DUT fixture is replaced by :data:`cocotb.top`.

.. autodecorator:: dut


.. _api-pytest-plugin-markers:

Markers
=======

.. module:: cocotb_tools.pytest.mark

Cocotb tests are ``async`` functions marked with ``@pytest.mark.cocotb``,
or functions decorated with :func:`cocotb.test`.
Standard pytest marks (``skip``, ``skipif``, ``xfail``, ``parametrize``, ...) work on cocotb tests.

.. autodecorator:: cocotb

.. autodecorator:: cocotb_timeout


.. _api-pytest-plugin-runner:

Runner
======

.. module:: cocotb_tools.pytest.runner

.. autoclass:: FixtureRunner
    :members:
    :show-inheritance:

Arguments passed to :meth:`~FixtureRunner.build` and :meth:`~FixtureRunner.test` are combined
with the ``--cocotb-*`` options:

* Single values (library, timescale, seed, ...): the argument wins, the option is used when the argument is not set.
* Lists (includes, build arguments, plusargs, ...): the option values are appended to the argument values.
* Dictionaries (defines, parameters, environment): the option values update the argument values.
* Flags (``always``, ``clean``, ``waves``, ``verbose``, ``gui``): enabled by either.

The ``build_dir`` and ``test_dir`` default to ``<cocotb_build_dir>/<path of the test module without extension>``.
When running with `pytest-xdist`_ the name of the worker (for example ``gw0``) is appended.


.. _api-pytest-plugin-identifiers:

Test Identifiers
================

.. list-table::
    :header-rows: 1

    * - Item
      - Identifier
    * - Cocotb runner
      - ``<module path>::<DUT fixture name>``
    * - Cocotb test
      - ``<module path>::<DUT fixture name>::<module>.<test name>``
    * - Parametrized cocotb test
      - ``<module path>::<DUT fixture name>::<module>.<test name>[<id>]``
    * - Replicated cocotb runner (with `pytest-xdist`_)
      - ``<module path>::<DUT fixture name>[shard<N>]``

Example: ``tests/test_dff.py::dut::test_dff.test_capture[42]``.
Identifiers of cocotb tests do not depend on the number of `pytest-xdist`_ workers.

Pytest reports cocotb runners as ``cocotb runner`` in the summary line and as ``COCOTB RUNNER`` in verbose output.
Failures of cocotb runners are printed first under ``COCOTB RUNNER FAILURES``.


.. _pytest-plugin-options:

Options
=======

Every option can be set (from the highest to the lowest priority):

1. On the command line: ``--cocotb-build-dir``.
2. In a configuration file such as ``pyproject.toml`` or ``pytest.ini``: ``cocotb_build_dir``.
3. With an environment variable: ``COCOTB_BUILD_DIR``.
4. By the default value.

List them with ``pytest --help``.

.. argparse::
   :module: cocotb_tools.pytest.plugin
   :func: _options_for_documentation
   :prog: pytest

.. _pytest-xdist: https://github.com/pytest-dev/pytest-xdist
