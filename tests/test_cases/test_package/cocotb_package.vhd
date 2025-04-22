-- Copyright cocotb contributors
-- Licensed under the Revised BSD License, see LICENSE for details.
-- SPDX-License-Identifier: BSD-3-Clause

use work.cocotb_package_pkg_1.all;
use work.cocotb_package_pkg_2.all;
library other;

entity cocotb_package is
end entity cocotb_package;

architecture test of cocotb_package is
    constant other_five_int : integer := other.cocotb_package_pkg_1.five_int;
begin
end architecture test;
