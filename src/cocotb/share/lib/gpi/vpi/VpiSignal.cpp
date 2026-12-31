// Copyright cocotb contributors
// Copyright (c) 2013, 2018 Potential Ventures Ltd
// Copyright (c) 2013 SolarFlare Communications Inc
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

#include <gpi.h>
#include <vpi_user_ext.h>

#include <cassert>

#include "../logging.hpp"
#include "./VpiImpl.hpp"

VpiSignalObjHdl::~VpiSignalObjHdl() {
    // Pseudo-handles into multi-dimensional packed arrays borrow the real
    // array's handle.
    if (m_owns_handle) vpi_free_object(get_handle<vpiHandle>());
}

int VpiSignalObjHdl::initialise(const std::string &name,
                                const std::string &fq_name) {
    int32_t type = vpi_get(vpiType, GpiObjHdl::get_handle<vpiHandle>());
    if ((vpiIntVar == type) || (vpiIntegerVar == type) ||
        (vpiIntegerNet == type)) {
        m_num_elems = vpi_get(vpiSize, GpiObjHdl::get_handle<vpiHandle>());
    } else if (vpiRealNet == type) {
        m_num_elems = 64;
    } else {
        m_num_elems = vpi_get(vpiSize, GpiObjHdl::get_handle<vpiHandle>());

        if (GpiObjHdl::get_type() == GPI_STRING) {
            m_indexable = false;  // Don't want to iterate over indices
            m_range_left = 0;
            m_range_right = m_num_elems - 1;
            m_range_dir = GPI_RANGE_UP;
        } else if (type == vpiConstant || type == vpiParameter) {
            // TODO handle parameters correctly instead of making them opaque
            // packed array like objects
            m_indexable = false;
            m_range_left = 0;
            m_range_right = m_num_elems - 1;
            m_range_dir = GPI_RANGE_UP;
        } else if (GpiObjHdl::get_type() == GPI_PACKED_STRUCT ||
                   GpiObjHdl::get_type() == GPI_PACKED_UNION) {
            // A packed struct or union is a vector (vpiVector is TRUE) but
            // has no packed range of its own (IEEE 1800-2023 37.17), so it
            // cannot be indexed. vpiSize is its width in bits.
            m_indexable = false;
            m_range_left = -1;
            m_range_right = -1;
            m_range_dir = GPI_RANGE_NO_DIR;
            LOG_DEBUG("VPI: %s is a packed %s of %d bits", name.c_str(),
                      vpi_get_str(vpiType, GpiObjHdl::get_handle<vpiHandle>()),
                      m_num_elems);
        } else if (GpiObjHdl::get_type() == GPI_LOGIC) {
            // A scalar has no packed range to discover.
            m_indexable = false;
            m_range_left = 0;
            // TODO can this ever be more than 1? Should range be NO_DIR instead
            // of UP? i.e. should getting these properties fail?
            m_range_right = m_num_elems - 1;
            m_range_dir = GPI_RANGE_UP;
        } else if (GpiObjHdl::get_type() == GPI_PACKED_ARRAY ||
                   GpiObjHdl::get_type() == GPI_LOGIC_ARRAY /* GHDL */) {
            vpiHandle hdl = GpiObjHdl::get_handle<vpiHandle>();
            vpiHandle iter = vpi_iterate(vpiRange, hdl);

            /* Only ever need the first "range" */
            if (iter != NULL) {
                vpiHandle rangeHdl = vpi_scan(iter);

                if (rangeHdl != NULL) {
                    DEFER(vpi_free_object(iter));
                    DEFER(vpi_free_object(rangeHdl));

                    if (get_range_bounds(rangeHdl, m_range_left,
                                         m_range_right)) {
                        // LCOV_EXCL_START
                        LOG_ERROR(
                            "VPI: Unable to get range bounds for %s of type %s "
                            "(%d)",
                            name.c_str(), vpi_get_str(vpiType, hdl), type);
                        check_vpi_error();
                        return -1;
                        // LCOV_EXCL_STOP
                    }
                }
                // LCOV_EXCL_START
                else {
                    LOG_ERROR("VPI: Unable to get range for %s of type %s (%d)",
                              name.c_str(), vpi_get_str(vpiType, hdl), type);
                    return -1;
                }
                // LCOV_EXCL_STOP
            } else if (get_range_bounds(hdl, m_range_left, m_range_right)) {
                LOG_WARN(
                    "VPI: Cannot discover range bounds, guessing based "
                    "on elements");
                m_range_left = 0;
                m_range_right = m_num_elems - 1;
            }

            m_indexable = true;
            // Verilog has no concept of null ranges, yeah this makes a bad
            // assumption for GHDL, but oh well.
            m_range_dir =
                m_range_left > m_range_right ? GPI_RANGE_DOWN : GPI_RANGE_UP;
        }
    }
    LOG_DEBUG("VPI: %s initialized. Size: %d, Indexable: %s, Range: [%d:%d]",
              name.c_str(), m_num_elems, m_indexable ? "true" : "false",
              m_range_left, m_range_right);
    return GpiObjHdl::initialise(name, fq_name);
}

const char *VpiSignalObjHdl::get_signal_value_binstr() {
    s_vpi_value value_s = {vpiBinStrVal, {NULL}};

    vpi_get_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s);
    check_vpi_error();

    return value_s.value.str;
}

const char *VpiSignalObjHdl::get_signal_value_str() {
    s_vpi_value value_s = {vpiStringVal, {NULL}};

    vpi_get_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s);
    check_vpi_error();

    return value_s.value.str;
}

double VpiSignalObjHdl::get_signal_value_real() {
    s_vpi_value value_s = {vpiRealVal, {NULL}};

    vpi_get_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s);
    check_vpi_error();

    return value_s.value.real;
}

long VpiSignalObjHdl::get_signal_value_long() {
    s_vpi_value value_s = {vpiIntVal, {NULL}};

    vpi_get_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s);
    check_vpi_error();

    return value_s.value.integer;
}

int VpiSignalObjHdl::get_signal_value_vec(uint32_t *aval, uint32_t *bval,
                                          size_t num_words) {
#ifdef GHDL
    // GHDL has known issues with vpiVectorVal; fall back to vpiBinStrVal.
    (void)aval;
    (void)bval;
    (void)num_words;
    return -1;
#else
    if (!m_allow_vec_val || m_num_elems <= 0) {
        return -1;
    }
    const size_t expected_words = (static_cast<size_t>(m_num_elems) + 31) / 32;
    if (num_words < expected_words) {
        return -1;
    }

    s_vpi_value value_s = {vpiVectorVal, {NULL}};
    vpi_get_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s);
    check_vpi_error();

    if (value_s.value.vector == NULL) {
        return -1;
    }

    const p_vpi_vecval vec = value_s.value.vector;
    const size_t last = expected_words - 1;
    uint32_t any_bval = 0;
    for (size_t i = 0; i < last; ++i) {
        aval[i] = static_cast<uint32_t>(vec[i].aval);
        bval[i] = static_cast<uint32_t>(vec[i].bval);
        any_bval |= bval[i];
    }

    uint32_t top_a = static_cast<uint32_t>(vec[last].aval);
    uint32_t top_b = static_cast<uint32_t>(vec[last].bval);
    const unsigned int rem = static_cast<unsigned int>(m_num_elems) & 31U;
    if (rem != 0) {
        const uint32_t mask = (1U << rem) - 1U;
        top_a &= mask;
        top_b &= mask;
    }
    aval[last] = top_a;
    bval[last] = top_b;
    any_bval |= top_b;

    return any_bval != 0 ? 1 : 0;
#endif
}

// Value related functions
int VpiSignalObjHdl::set_signal_value(int32_t value, gpi_set_action action) {
    s_vpi_value value_s;

    value_s.value.integer = static_cast<PLI_INT32>(value);
    value_s.format = vpiIntVal;

    return set_signal_value(value_s, action);
}

int VpiSignalObjHdl::set_signal_value(double value, gpi_set_action action) {
    s_vpi_value value_s;

    value_s.value.real = value;
    value_s.format = vpiRealVal;

    return set_signal_value(value_s, action);
}

int VpiSignalObjHdl::set_signal_value_binstr(std::string &value,
                                             gpi_set_action action) {
    s_vpi_value value_s;

    std::vector<char> writable(value.begin(), value.end());
    writable.push_back('\0');

    value_s.value.str = &writable[0];
    value_s.format = vpiBinStrVal;

    return set_signal_value(value_s, action);
}

int VpiSignalObjHdl::set_signal_value_str(std::string &value,
                                          gpi_set_action action) {
    s_vpi_value value_s;

    std::vector<char> writable(value.begin(), value.end());
    writable.push_back('\0');

    value_s.value.str = &writable[0];
    value_s.format = vpiStringVal;

    return set_signal_value(value_s, action);
}

int VpiSignalObjHdl::set_signal_value_vec(const uint32_t *aval,
                                          const uint32_t *bval,
                                          size_t num_words,
                                          gpi_set_action action) {
#ifdef GHDL
    // GHDL has known issues with vpiVectorVal; fall back to vpiBinStrVal.
    (void)aval;
    (void)bval;
    (void)num_words;
    (void)action;
    return -1;
#else
    if (!m_allow_vec_val || m_num_elems <= 0) {
        return -1;
    }
    const size_t expected_words = (static_cast<size_t>(m_num_elems) + 31) / 32;
    if (num_words < expected_words) {
        return -1;
    }

    constexpr size_t STACK_WORDS = 128;
    s_vpi_vecval stack_vec[STACK_WORDS];
    std::vector<s_vpi_vecval> heap_vec;
    s_vpi_vecval *vec = stack_vec;
    if (expected_words > STACK_WORDS) {
        heap_vec.resize(expected_words);
        vec = heap_vec.data();
    }

    const size_t last = expected_words - 1;
    for (size_t i = 0; i < last; ++i) {
        vec[i].aval = static_cast<PLI_INT32>(aval[i]);
        vec[i].bval = bval ? static_cast<PLI_INT32>(bval[i]) : 0;
    }
    uint32_t top_a = aval[last];
    uint32_t top_b = bval ? bval[last] : 0U;
    const unsigned int rem = static_cast<unsigned int>(m_num_elems) & 31U;
    if (rem != 0) {
        const uint32_t mask = (1U << rem) - 1U;
        top_a &= mask;
        top_b &= mask;
    }
    vec[last].aval = static_cast<PLI_INT32>(top_a);
    vec[last].bval = static_cast<PLI_INT32>(top_b);

    s_vpi_value value_s;
    value_s.format = vpiVectorVal;
    value_s.value.vector = vec;

    return set_signal_value(value_s, action);
#endif
}

int VpiSignalObjHdl::set_signal_value(s_vpi_value value_s,
                                      gpi_set_action action) {
    PLI_INT32 vpi_put_flag = -1;
    s_vpi_time vpi_time_s;

    vpi_time_s.type = vpiSimTime;
    vpi_time_s.high = 0;
    vpi_time_s.low = 0;

    switch (action) {
        case GPI_DEPOSIT:
#if defined(MODELSIM) || defined(IUS)
            // Xcelium and Questa do not like setting string variables using
            // vpiInertialDelay.
            if (vpiStringVar ==
                vpi_get(vpiType, GpiObjHdl::get_handle<vpiHandle>())) {
                vpi_put_flag = vpiNoDelay;
            } else {
                vpi_put_flag = vpiInertialDelay;
            }
#else
            vpi_put_flag = vpiInertialDelay;
#endif
            break;
        case GPI_FORCE:
            vpi_put_flag = vpiForceFlag;
            break;
        case GPI_RELEASE:
            // Best to pass its current value to the sim when releasing
            vpi_get_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s);
            vpi_put_flag = vpiReleaseFlag;
            break;
        case GPI_NO_DELAY:
            vpi_put_flag = vpiNoDelay;
            break;
        default:
            assert(0);
    }

    if (vpi_put_flag == vpiNoDelay) {
        vpi_put_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s, NULL,
                      vpiNoDelay);
    } else {
        vpi_put_value(GpiObjHdl::get_handle<vpiHandle>(), &value_s, &vpi_time_s,
                      vpi_put_flag);
    }

    check_vpi_error();

    return 0;
}

GpiCbHdl *VpiSignalObjHdl::register_value_change_callback(
    gpi_edge edge, int (*cb_func)(void *), void *cb_data) {
    VpiValueCbHdl *cb_hdl = new VpiValueCbHdl(this->m_impl, this, edge);
    if (cb_hdl->arm()) {
        delete cb_hdl;
        return NULL;
    }
    cb_hdl->set_cb_info(cb_func, cb_data);
    return cb_hdl;
}
