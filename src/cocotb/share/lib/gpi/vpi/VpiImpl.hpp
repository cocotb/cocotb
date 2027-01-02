// Copyright cocotb contributors
// Copyright (c) 2013, 2018 Potential Ventures Ltd
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

#ifndef COCOTB_VPI_IMPL_H_
#define COCOTB_VPI_IMPL_H_

#include <exports.h>
#include <gpi.h>

#include <cstring>
#include <map>
#include <vector>

#include "../gpi_priv.hpp"
#include "../logging.hpp"
#include "_vendor/vpi/sv_vpi_user.h"

#ifdef COCOTBVPI_EXPORTS
#define COCOTBVPI_EXPORT COCOTB_EXPORT
#else
#define COCOTBVPI_EXPORT COCOTB_IMPORT
#endif

// TODO Move the check_vpi_error stuff into another file

// Should be run after every VPI call to check error status
static inline void __check_vpi_error(const char *file, const char *func,
                                     long line) {
    if (!gpi_debug_enabled) {
        return;
    }

    s_vpi_error_info info;
    enum gpi_log_level loglevel;

    memset(&info, 0, sizeof(info));
    auto error_occured = vpi_chk_error(&info);
    if (!error_occured) {
        return;
    }

    switch (info.level) {
        case vpiNotice:
            loglevel = GPI_INFO;
            break;
        case vpiWarning:
            loglevel = GPI_WARNING;
            break;
        case vpiError:
            loglevel = GPI_ERROR;
            break;
        case vpiSystem:
        case vpiInternal:
            loglevel = GPI_CRITICAL;
            break;
        default:
            loglevel = GPI_WARNING;
    }

    LOG_EXPLICIT(
        "gpi", loglevel, file, func, line, "VPI Internal Error: %s @ %s:%d: %s",
        gpi_log_level_to_str(loglevel), info.file, info.line, info.message);
}

gpi_objtype to_gpi_objtype(int32_t vpitype, int num_elements = 0,
                           bool is_vector = false);

// Borrows obj and releases the bound handles.
// Returns 0 on success, -1 on failure.
int get_range_bounds(vpiHandle obj, int &left, int &right);

#define check_vpi_error()                                \
    do {                                                 \
        __check_vpi_error(__FILE__, __func__, __LINE__); \
    } while (0)

class VpiCbHdl : public GpiCbHdlBase {
  public:
    VpiCbHdl(GpiImplInterface *impl);

    int arm() override;
    int remove() override;
    int run() override;

  protected:
    s_vpi_time vpi_time;
    bool m_removed = false;

    /** Release the handle of a one-shot callback that has fired.
     *
     * IEEE 1800-2023 37.2.2 lists no automatic release for a fired callback,
     * so on a conforming simulator the handle stays valid (and allocated)
     * until it is released. Icarus deletes the callback object as soon as it
     * fires (vvp/vpi_callback.cc sync_cb::run_run), so releasing there is a
     * use-after-free, and Questa's behavior changed between releases (see
     * test_trigger_memory_leak). Only simulators known to keep the handle
     * alive release it here.
     */
    void release_fired_handle() {
#if defined(IUS) || defined(VCS) || defined(ALDEC)
        vpi_release_handle(get_handle<vpiHandle>());
#endif
    }

  public:
    s_cb_data cb_data;
};

class VpiSignalObjHdl;

class VpiValueCbHdl : public VpiCbHdl {
  public:
    VpiValueCbHdl(GpiImplInterface *impl, VpiSignalObjHdl *sig, gpi_edge edge);
    int run() override;

  private:
    s_vpi_value m_vpi_value;
    GpiSignalObjHdl *m_signal;
    gpi_edge m_edge;
};

class VpiTimedCbHdl : public VpiCbHdl {
  public:
    VpiTimedCbHdl(GpiImplInterface *impl, uint64_t time);
};

class VpiReadOnlyCbHdl : public VpiCbHdl {
  public:
    VpiReadOnlyCbHdl(GpiImplInterface *impl);
};

class VpiNextPhaseCbHdl : public VpiCbHdl {
  public:
    VpiNextPhaseCbHdl(GpiImplInterface *impl);
};

class VpiReadWriteCbHdl : public VpiCbHdl {
  public:
    VpiReadWriteCbHdl(GpiImplInterface *impl);
};

class VpiStartupCbHdl : public VpiCbHdl {
  public:
    VpiStartupCbHdl(GpiImplInterface *impl);

    // Too many sims get upset trying to remove startup callbacks so we just
    // don't try. TODO Is this still accurate?

    int run() override {
        int res = 0;
        if (!m_removed) {
            res = m_cb_func(m_cb_data);
        } else {
            LOG_TRACE("[ VPI (startup) ] callback is removed");
        }
        release_fired_handle();
        delete this;
        return res;
    }

    int remove() override {
        m_removed = true;
        return 0;
    }
};

class VpiShutdownCbHdl : public VpiCbHdl {
  public:
    VpiShutdownCbHdl(GpiImplInterface *impl);

    // Too many sims get upset trying to remove startup callbacks so we just
    // don't try. TODO Is this still accurate?

    int run() override {
        int res = 0;
        if (!m_removed) {
            res = m_cb_func(m_cb_data);
        } else {
            LOG_TRACE("[ VPI (shutdown) ] callback is removed");
        }
        release_fired_handle();
        delete this;
        return res;
    }

    int remove() override {
        m_removed = true;
        return 0;
    }
};

class VpiArrayObjHdl : public GpiObjHdl {
  public:
    VpiArrayObjHdl(GpiImplInterface *impl, vpiHandle hdl, gpi_objtype objtype,
                   bool owns_handle = true)
        : GpiObjHdl(impl, hdl, objtype, false, owns_handle) {}
    ~VpiArrayObjHdl() override;

    int initialise(const std::string &name,
                   const std::string &fq_name) override;
};

class VpiObjHdl : public GpiObjHdl {
  public:
    VpiObjHdl(GpiImplInterface *impl, vpiHandle hdl, gpi_objtype objtype,
              bool owns_handle = true)
        : GpiObjHdl(impl, hdl, objtype, false, owns_handle) {}
    // An interface-array port pseudo-object with its declared bounds.
    VpiObjHdl(GpiImplInterface *impl, vpiHandle hdl, int left, int right);
    ~VpiObjHdl() override;

    const char *get_definition_name() override;
    const char *get_definition_file() override;
};

class VpiSignalObjHdl : public GpiSignalObjHdl {
  public:
    VpiSignalObjHdl(GpiImplInterface *impl, vpiHandle hdl, gpi_objtype objtype,
                    bool is_const, bool owns_handle = true)
        : GpiSignalObjHdl(impl, hdl, objtype, is_const, owns_handle) {}
    ~VpiSignalObjHdl() override;

    const char *get_signal_value_binstr() override;
    const char *get_signal_value_str() override;
    double get_signal_value_real() override;
    long get_signal_value_long() override;
    int get_signal_value_vec(uint32_t *aval, uint32_t *bval,
                             size_t num_words) override;

    int set_signal_value(const int32_t value, gpi_set_action action) override;
    int set_signal_value(const double value, gpi_set_action action) override;
    int set_signal_value_binstr(std::string &value,
                                gpi_set_action action) override;
    int set_signal_value_str(std::string &value,
                             gpi_set_action action) override;
    int set_signal_value_vec(const uint32_t *aval, const uint32_t *bval,
                             size_t num_words, gpi_set_action action) override;

    /* Value change callback accessor */
    int initialise(const std::string &name,
                   const std::string &fq_name) override;
    GpiCbHdl *register_value_change_callback(gpi_edge edge,
                                             int (*function)(void *),
                                             void *cb_data) override;
    int get_signed() override;
    void set_allow_vec_val(bool allow) { m_allow_vec_val = allow; }

  private:
    int set_signal_value(s_vpi_value value, gpi_set_action action);
    bool m_allow_vec_val = true;
};

#ifdef VERILATOR
static inline bool is_packed_parent(gpi_objtype obj_type) {
    return obj_type == GPI_PACKED_ARRAY || obj_type == GPI_PACKED_STRUCT ||
           obj_type == GPI_PACKED_UNION || obj_type == GPI_LOGIC_ARRAY;
}
#endif

class VpiIterator : public GpiIterator {
  public:
    VpiIterator(GpiImplInterface *impl, GpiObjHdl *hdl);

    ~VpiIterator() override;

    Status next_handle(std::string &name, GpiObjHdl **hdl,
                       void **raw_hdl) override;

  private:
    vpiHandle m_iterator;
    int64_t m_next_index = 0;
    static std::map<int32_t, std::vector<int32_t>>
        iterate_over;                         /* Possible mappings */
    std::vector<int32_t> *selected = nullptr; /* Mapping currently in use */
    std::vector<int32_t>::iterator one2many;
};

// Base class for simple iterator that only iterates over a single type
class VpiSingleIterator : public GpiIterator {
  public:
    VpiSingleIterator(GpiImplInterface *impl, GpiObjHdl *hdl, int32_t vpitype)
        : GpiIterator(impl, hdl)

    {
        vpiHandle vpi_hdl = m_parent->get_handle<vpiHandle>();
        m_iterator = vpi_iterate(vpitype, vpi_hdl);
        if (NULL == m_iterator) {
            LOG_DEBUG("vpi_iterate returned NULL for type %d for object %s(%d)",
                      vpitype, vpi_get_str(vpiType, vpi_hdl),
                      vpi_get(vpiType, vpi_hdl));
            return;
        }
    }

    ~VpiSingleIterator() override {
        // Non-NULL only if iteration was abandoned before vpi_scan() returned
        // NULL and freed it.
        if (m_iterator) vpi_free_object(m_iterator);
    }

    Status next_handle(std::string &name, GpiObjHdl **hdl,
                       void **raw_hdl) override;

  protected:
    vpiHandle m_iterator = nullptr;
};

class VpiPackageIterator : public GpiIterator {
  public:
    VpiPackageIterator(GpiImplInterface *impl)
        : GpiIterator(impl, nullptr)

    {
        // Questa doesn't support iteration over vpiPackage but everything
        // supports vpiInstance which is a superset
        m_iterator = vpi_iterate(vpiInstance, nullptr);
        if (NULL == m_iterator) {
            LOG_WARN(
                "vpi_iterate returned NULL for type vpiInstance for object "
                "NULL");
            return;
        }
    }

    ~VpiPackageIterator() override {
        // Non-NULL only if iteration was abandoned before vpi_scan() returned
        // NULL and freed it.
        if (m_iterator) vpi_free_object(m_iterator);
    }

    Status next_handle(std::string &name, GpiObjHdl **hdl,
                       void **raw_hdl) override;

  private:
    vpiHandle m_iterator = nullptr;
};

class VpiRootIterator : public GpiIterator {
  private:
    vpiHandle m_iterator = nullptr;

  public:
    VpiRootIterator(GpiImplInterface *impl) : GpiIterator(impl, NULL) {
        m_iterator = vpi_iterate(vpiModule, NULL);
        check_vpi_error();

        if (!m_iterator) {
            LOG_INFO("No root handle visible via VPI");
        }
    }

    ~VpiRootIterator() override {
        // Non-NULL only if iteration was abandoned before vpi_scan() returned
        // NULL and freed it.
        if (m_iterator) vpi_free_object(m_iterator);
    }

    Status next_handle(std::string &name, GpiObjHdl **hdl,
                       void **raw_hdl) override;
};

class VpiImpl : public GpiImplInterface {
  public:
    VpiImpl(const std::string &name) : GpiImplInterface(name) {}

    /* Sim related */
    void sim_end(void) override;
    void get_sim_time(uint32_t *high, uint32_t *low) override;
    void get_sim_precision(int32_t *precision) override;
    const char *get_simulator_product() override;
    const char *get_simulator_version() override;
    int get_simulator_args(int *argc, char const *const **argv) override;

    /* Hierarchy related */
    GpiObjHdl *get_root_handle(const char *name) override;
    GpiObjHdl *get_actual(GpiObjHdl *obj_hdl) override;
    GpiIterator *iterate_handle(GpiObjHdl *obj_hdl,
                                gpi_iterator_sel type) override;
    GpiObjHdl *next_handle(GpiIterator *iter);

    /* Callback related, these may (will) return the same handle*/
    GpiCbHdl *register_timed_callback(uint64_t time, int (*function)(void *),
                                      void *cb_data) override;
    GpiCbHdl *register_readonly_callback(int (*function)(void *),
                                         void *cb_data) override;
    GpiCbHdl *register_nexttime_callback(int (*function)(void *),
                                         void *cb_data) override;
    GpiCbHdl *register_readwrite_callback(int (*function)(void *),
                                          void *cb_data) override;
    GpiCbHdl *register_start_of_sim_time_callback(int (*cb_func)(void *),
                                                  void *cb_data) override;
    GpiCbHdl *register_end_of_sim_time_callback(int (*cb_func)(void *),
                                                void *cb_data) override;
    GpiObjHdl *get_child_by_name(const std::string &name,
                                 GpiObjHdl *parent) override;
    GpiObjHdl *get_child_by_index(int32_t index, GpiObjHdl *parent) override;
    GpiObjHdl *get_child_from_handle(void *raw_hdl, GpiObjHdl *parent) override;
    static const char *reason_to_string(int reason);

    /** Wrap a VPI handle in a GPI object.
     *
     * On success the returned object takes ownership of new_hdl when
     * owns_handle is true. On failure (NULL return) the caller still owns
     * new_hdl.
     */
    GpiObjHdl *create_gpi_obj_from_handle(
        vpiHandle new_hdl, const std::string &name, const std::string &fq_name,
        bool owns_handle = true, gpi_objtype packed_kind_hint = GPI_UNKNOWN);

    static bool compare_generate_labels(const std::string &a,
                                        const std::string &b);

    const char *get_type_delimiter(GpiObjHdl *obj_hdl);

  private:
    /** Full name of an object in the simulator's namespace.
     *
     * It differs from the GPI full name when the object was reached through
     * an interface reference, because the handle is always the actual object.
     * It is computed from the handle, so handles do not store a second path.
     */
    std::string get_actual_path(GpiObjHdl *obj_hdl);

    std::string m_product;
    std::string m_version;
    int m_argc = 0;
    char const *const *m_argv = nullptr;
};

#endif /*COCOTB_VPI_IMPL_H_  */
