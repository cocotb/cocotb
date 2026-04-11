// Copyright cocotb contributors
// Copyright (c) 2013 Potential Ventures Ltd
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

#include <cstring>

#include "../logging.hpp"
#include "./VhpiImpl.hpp"
#include "_vendor/vhpi/vhpi_user.h"
#include "gpi.h"
#include "share/lib/gpi/gpi_priv.hpp"

// Main entry point for callbacks from simulator
void handle_vhpi_callback(const vhpiCbDataT *cb_data) {
    SIM_TO_GPI(VHPI, cb_data->user_data,
               VhpiImpl::reason_to_string(cb_data->reason));

    VhpiCbHdl *cb_hdl = (VhpiCbHdl *)cb_data->user_data;

    int error = (!cb_hdl);
    // LCOV_EXCL_START
    if (error) {
        LOG_CRITICAL("VHPI: Callback data corrupted: ABORTING");
    }
    // LCOV_EXCL_STOP

    // Ignore callbacks that fire after finalizing. Since we have to finalize on
    // the way out of the last callback where gpi_finish was called, we can end
    // up with end of simulation callbacks even after finishing.
    if (gpi_is_finalizing()) {
        LOG_DEBUG("VPI: Callback fired while finalizing, ignoring");
        return;
    }

    // Must come before run() because run() may delete the callback handle if it
    // is a one-shot callback.
    const bool is_shutdown_cb = cb_hdl->cb_data.reason == vhpiCbEndOfSimulation;

    if (!error) {
        GPI_TO_USER_CB(VHPI);
        error = cb_hdl->run();
        USER_CB_TO_GPI(VHPI);
    }

    if (error) {
        gpi_finish();
    }

    // Ensure shutdown callbacks are called if the simulation is finalizing
    // before the shutdown callback is called. Also call into the simulator to
    // finish it.
    if (gpi_is_finalizing() && !is_shutdown_cb) {
        gpi_end_of_sim_time();
        gpi_finalize();
        gpi_end_sim();
    } else if (gpi_is_finalizing()) {
        gpi_finalize();
    }

    GPI_TO_SIM(VHPI, cb_data->user_data);
}

VhpiCbHdl::VhpiCbHdl(GpiImplInterface *impl) : GpiCbHdlBase(impl) {
    cb_data.reason = 0;
    cb_data.cb_rtn = handle_vhpi_callback;
    cb_data.obj = NULL;
    cb_data.time = NULL;
    cb_data.value = NULL;
    cb_data.user_data = (char *)this;

    vhpi_time.high = 0;
    vhpi_time.low = 0;
}

int VhpiCbHdl::remove() {
    auto err = vhpi_remove_cb(get_handle<vhpiHandleT>());
    // LCOV_EXCL_START
    if (err) {
        LOG_DEBUG("VHPI: Unable to remove callback!");
        check_vhpi_error();
        // If we fail to remove the callback, mark it as removed so once it
        // fires we can squash it then remove the callback cleanly.
        m_removed = true;
    }
    // LCOV_EXCL_STOP
    else {
        delete this;
    }
    return 0;
}

int VhpiCbHdl::arm() {
    vhpiHandleT new_hdl = vhpi_register_cb(&cb_data, vhpiReturnCb);
    LOG_TRACE("VHPI: Registered callback %p for reason %s", this,
              VhpiImpl::reason_to_string(cb_data.reason));

    // LCOV_EXCL_START
    if (!new_hdl) {
        check_vhpi_error();
        LOG_ERROR(
            "VHPI: Unable to register a callback handle for VHPI type "
            "%s(%d)",
            VhpiImpl::reason_to_string(cb_data.reason), cb_data.reason);
        check_vhpi_error();
        return -1;
    }
    // LCOV_EXCL_STOP

    LOG_TRACE("VHPI: Registered callback %p for reason %s", new_hdl,
              VhpiImpl::reason_to_string(cb_data.reason));

    m_obj_hdl = new_hdl;
    return 0;
}

int VhpiCbHdl::run() {
    int res = 0;

    // LCOV_EXCL_START
    if (!m_removed) {
        // Only call up if not removed.
        res = m_cb_func(m_cb_data);
    }
    // LCOV_EXCL_STOP

    // Many callbacks in VHPI are recurring, so we try to remove them after they
    // fire. For the callbacks that aren't recurring, this doesn't seem to make
    // the simulator unhappy, so whatever.
    auto err = vhpi_remove_cb(get_handle<vhpiHandleT>());
    // LCOV_EXCL_START
    if (err) {
        LOG_DEBUG("VHPI: Unable to remove callback!");
        check_vhpi_error();
        if (cb_data.reason == vhpiCbAfterDelay) {
            // One-time callback: it is now mature and will never fire again,
            // so the wrapper would leak. Release the handle instead.
            if (vhpi_release_handle(get_handle<vhpiHandleT>())) {
                check_vhpi_error();
            }
            delete this;
        } else {
            // Repetitive callback: squash it when it fires again and retry
            // the removal then.
            m_removed = true;
        }
    }
    // LCOV_EXCL_STOP
    else {
        delete this;
    }
    return res;
}

VhpiValueCbHdl::VhpiValueCbHdl(GpiImplInterface *impl, VhpiSignalObjHdl *sig,
                               gpi_edge edge)
    : VhpiCbHdl(impl), m_signal(sig), m_edge(edge) {
    cb_data.reason = vhpiCbValueChange;
    cb_data.time = &vhpi_time;
    cb_data.obj = m_signal->get_handle<vhpiHandleT>();
}

int VhpiValueCbHdl::run() {
    // LCOV_EXCL_START
    if (m_removed) {
        // An earlier vhpi_remove_cb() failed. Retry now that the callback has
        // fired again; on success vhpi_remove_cb() releases the handle and the
        // wrapper can go. Otherwise keep squashing until it succeeds.
        if (!vhpi_remove_cb(get_handle<vhpiHandleT>())) {
            delete this;
        }
        return 0;
    }
    // LCOV_EXCL_STOP

    bool pass = false;
    switch (m_edge) {
        case GPI_RISING: {
            pass = !strcmp(m_signal->get_signal_value_binstr(), "1");
            break;
        }
        case GPI_FALLING: {
            pass = !strcmp(m_signal->get_signal_value_binstr(), "0");
            break;
        }
        case GPI_VALUE_CHANGE: {
            pass = true;
            break;
        }
    }

    int res = 0;
    if (pass) {
        res = m_cb_func(m_cb_data);

        // Remove recurring callback once fired
        auto err = vhpi_remove_cb(get_handle<vhpiHandleT>());
        // LCOV_EXCL_START
        if (err) {
            LOG_DEBUG("VHPI: Unable to remove callback!");
            check_vhpi_error();
            // If we fail to remove the callback, mark it as removed so if it
            // fires we can squash it.
            m_removed = true;
        }
        // LCOV_EXCL_STOP
        else {
            delete this;
        }

    }  // else Don't remove and let it fire again.

    return res;
}

VhpiStartupCbHdl::VhpiStartupCbHdl(GpiImplInterface *impl) : VhpiCbHdl(impl) {
    cb_data.reason = vhpiCbStartOfSimulation;
}

VhpiShutdownCbHdl::VhpiShutdownCbHdl(GpiImplInterface *impl) : VhpiCbHdl(impl) {
    cb_data.reason = vhpiCbEndOfSimulation;
}

VhpiTimedCbHdl::VhpiTimedCbHdl(GpiImplInterface *impl, uint64_t time)
    : VhpiCbHdl(impl) {
    vhpi_time.high = (uint32_t)(time >> 32);
    vhpi_time.low = (uint32_t)(time);

    cb_data.reason = vhpiCbAfterDelay;
    cb_data.time = &vhpi_time;
}

VhpiReadWriteCbHdl::VhpiReadWriteCbHdl(GpiImplInterface *impl)
    : VhpiCbHdl(impl) {
    cb_data.reason = vhpiCbRepLastKnownDeltaCycle;
    cb_data.time = &vhpi_time;
}

VhpiReadOnlyCbHdl::VhpiReadOnlyCbHdl(GpiImplInterface *impl) : VhpiCbHdl(impl) {
    cb_data.reason = vhpiCbRepEndOfTimeStep;
    cb_data.time = &vhpi_time;
}

VhpiNextPhaseCbHdl::VhpiNextPhaseCbHdl(GpiImplInterface *impl)
    : VhpiCbHdl(impl) {
    cb_data.reason = vhpiCbRepNextTimeStep;
    cb_data.time = &vhpi_time;
}
