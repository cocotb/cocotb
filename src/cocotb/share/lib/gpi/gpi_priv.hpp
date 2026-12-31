// Copyright cocotb contributors
// Copyright (c) 2013, 2018 Potential Ventures Ltd
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

#ifndef COCOTB_GPI_PRIV_H_
#define COCOTB_GPI_PRIV_H_

#include <exports.h>
#include <gpi.h>

#include <string>

#include "../utils.hpp"  // xstr

#ifdef GPI_EXPORTS
#define GPI_EXPORT COCOTB_EXPORT
#else
#define GPI_EXPORT COCOTB_IMPORT
#endif

class GpiImplInterface;
class GpiIterator;
class GpiCbHdl;

class GpiCbHdl {
  public:
    virtual ~GpiCbHdl() = default;

    /** Remove the callback before it fires.
     *
     * This function should delete the object.
     */
    virtual int remove() = 0;

    /** Get the current user callback function and data. */
    virtual void get_cb_info(int (**cb_func)(void *),
                             void **cb_data) const noexcept = 0;
};

/* Base GPI class others are derived from */
class GPI_EXPORT GpiHdl {
  public:
    GpiHdl(GpiImplInterface *impl, void *hdl = NULL)
        : m_impl(impl), m_obj_hdl(hdl) {}
    virtual ~GpiHdl() = default;

    template <typename T>
    T get_handle() const {
        return static_cast<T>(m_obj_hdl);
    }

  private:
    GpiHdl() {}  // Disable default constructor

  public:
    GpiImplInterface *m_impl;                   // VPI/VHPI/FLI routines
    bool is_this_impl(GpiImplInterface *impl);  // Is the passed interface the
                                                // one this object uses?

  protected:
    void *m_obj_hdl;
};

/* GPI object handle, maps to a simulation object */
// An object is any item in the hierarchy
// Provides methods for iterating through children or finding by name
// Initial object is returned by call to GpiImplInterface::get_root_handle()
// Subsequent operations to get children go through this handle.
// GpiObjHdl::get_handle_by_name/get_handle_by_index are really factories
// that construct an object derived from GpiSignalObjHdl or GpiObjHdl
class GPI_EXPORT GpiObjHdl : public GpiHdl {
  public:
    GpiObjHdl(GpiImplInterface *impl, void *hdl = nullptr,
              gpi_objtype objtype = GPI_UNKNOWN, bool is_const = false,
              bool owns_handle = true)
        : GpiHdl(impl, hdl),
          m_type(objtype),
          m_const(is_const),
          m_owns_handle(owns_handle) {}

    virtual ~GpiObjHdl() = default;

    // TODO why do these even exist? Just return the string by ref and call
    // c_str.
    virtual const char *get_name_str();
    virtual const char *get_fullname_str();
    virtual const char *get_type_str();
    gpi_objtype get_type() { return m_type; };
    bool get_const() { return m_const; };
    int get_num_elems() { return m_num_elems; }
    int get_range_left() { return m_range_left; }
    int get_range_right() { return m_range_right; }
    gpi_range_dir get_range_dir() { return m_range_dir; }
    int get_indexable() { return m_indexable; }
    virtual int get_signed() { return -1; }

    const std::string &get_name();
    const std::string &get_fullname();

    virtual const char *get_definition_name() {
        return m_definition_name.c_str();
    };
    virtual const char *get_definition_file() {
        return m_definition_file.c_str();
    };

    bool is_native_impl(GpiImplInterface *impl);
    virtual int initialise(const std::string &name,
                           const std::string &full_name);

    /** Whether the destructor releases the underlying simulator handle.
     *
     * Pseudo-regions and pseudo-handles that borrow another object's handle
     * must never release it. The caller that hands a borrowed handle to a
     * constructor passes owns_handle=false.
     */
    bool owns_handle() const { return m_owns_handle; }
    void set_owns_handle(bool owns) { m_owns_handle = owns; }

  protected:
    int m_num_elems = 0;
    bool m_indexable = false;
    int m_range_left = -1;
    int m_range_right = -1;
    gpi_range_dir m_range_dir = GPI_RANGE_NO_DIR;
    std::string m_name = "unknown";
    std::string m_fullname = "unknown";

    std::string m_definition_name;
    std::string m_definition_file;

    gpi_objtype m_type;
    bool m_const;
    bool m_owns_handle;
};

/* GPI Signal object handle, maps to a simulation object */
//
// Identical to an object but adds additional methods for getting/setting the
// value of the signal (which doesn't apply to non signal items in the hierarchy
class GPI_EXPORT GpiSignalObjHdl : public GpiObjHdl {
  public:
    using GpiObjHdl::GpiObjHdl;

    virtual ~GpiSignalObjHdl() = default;
    // Provide public access to the implementation (composition vs inheritance)
    virtual const char *get_signal_value_binstr() = 0;
    virtual const char *get_signal_value_str() = 0;
    virtual double get_signal_value_real() = 0;
    virtual long get_signal_value_long() = 0;
    virtual int get_signal_value_vec(uint32_t * /*aval*/, uint32_t * /*bval*/,
                                     size_t /*num_words*/) {
        return -1;
    }

    int m_length = 0;

    virtual int set_signal_value(const int32_t value,
                                 gpi_set_action action) = 0;
    virtual int set_signal_value(const double value, gpi_set_action action) = 0;
    virtual int set_signal_value_str(std::string &value,
                                     gpi_set_action action) = 0;
    virtual int set_signal_value_binstr(std::string &value,
                                        gpi_set_action action) = 0;
    virtual int set_signal_value_vec(const uint32_t * /*aval*/,
                                     const uint32_t * /*bval*/,
                                     size_t /*num_words*/,
                                     gpi_set_action /*action*/) {
        return -1;
    }
    // virtual GpiCbHdl monitor_value(bool rising_edge) = 0; this was for the
    // triggers
    // but the explicit ones are probably better

    virtual GpiCbHdl *register_value_change_callback(
        gpi_edge edge, int (*gpi_function)(void *), void *gpi_cb_data) = 0;
};

/* GPI Callback handle */
// To set a callback it needs the signal to do this on,
// vpiHandle/vhpiHandleT for instance. The
class GPI_EXPORT GpiCbHdlBase : public GpiHdl, public GpiCbHdl {
  public:
    GpiCbHdlBase() = delete;
    GpiCbHdlBase(GpiImplInterface *impl) : GpiHdl(impl) {}

    /** Set user callback info
     *
     * Not on init to prevent having to pass around the arguments everywhere.
     * Secondary initialization routine. ONLY CALL ONCE!
     */
    void set_cb_info(int (*cb_func)(void *), void *cb_data) noexcept {
        this->m_cb_func = cb_func;
        this->m_cb_data = cb_data;
    }

    void get_cb_info(int (**cb_func)(void *),
                     void **cb_data) const noexcept override {
        if (cb_func) {
            *cb_func = m_cb_func;
        }
        if (cb_data) {
            *cb_data = m_cb_data;
        }
    }

    /** Arm the callback after construction.
     *
     * Calling virtual functions from constructors does not work as expected.
     * Secondary initialization routine. ONLY CALL ONCE!
     */
    virtual int arm() = 0;

    /** Run the callback.
     *
     * This function should delete the object if it can't fire again.
     */
    virtual int run() = 0;

  protected:
    int (*m_cb_func)(void *);  // GPI function to callback
    void *m_cb_data;           // GPI data supplied to "m_cb_func"
};

class GPI_EXPORT GpiIterator : public GpiHdl {
  public:
    enum Status {
        NATIVE,          // Fully resolved object was created
        NATIVE_NO_NAME,  // Native object was found but unable to fully create
        NOT_NATIVE,      // Non-native object was found but we did get a name
        NOT_NATIVE_NO_NAME,  // Non-native object was found without a name
        END
    };

    GpiIterator(GpiImplInterface *impl, GpiObjHdl *hdl)
        : GpiHdl(impl), m_parent(hdl) {}
    virtual ~GpiIterator() = default;

    virtual Status next_handle(std::string &name, GpiObjHdl **hdl, void **) {
        name = "";
        *hdl = NULL;
        return GpiIterator::END;
    }

    GpiObjHdl *get_parent() { return m_parent; }

  protected:
    GpiObjHdl *m_parent;
};

class GPI_EXPORT GpiImplInterface {
  public:
    GpiImplInterface(const std::string &name) : m_name(name) {}
    const char *get_name_c();
    const std::string &get_name_s();
    virtual ~GpiImplInterface() = default;

    /* Sim related */
    virtual void sim_end() = 0;
    virtual void get_sim_time(uint32_t *high, uint32_t *low) = 0;
    virtual void get_sim_precision(int32_t *precision) = 0;
    virtual const char *get_simulator_product() = 0;
    virtual const char *get_simulator_version() = 0;
    virtual int get_simulator_args(int *argc, char const *const **argv) = 0;

    /* Hierarchy related */
    virtual GpiObjHdl *get_child_by_name(const std::string &name,
                                         GpiObjHdl *parent) = 0;
    virtual GpiObjHdl *get_child_by_index(int32_t index, GpiObjHdl *parent) = 0;
    virtual GpiObjHdl *get_child_from_handle(void *raw_hdl,
                                             GpiObjHdl *parent) = 0;
    virtual GpiObjHdl *get_root_handle(const char *name) = 0;
    virtual GpiObjHdl *get_actual(GpiObjHdl *) { return nullptr; }
    virtual GpiIterator *iterate_handle(GpiObjHdl *obj_hdl,
                                        gpi_iterator_sel type) = 0;

    /* Callback related, these may (will) return the same handle */
    virtual GpiCbHdl *register_timed_callback(uint64_t time,
                                              int (*gpi_function)(void *),
                                              void *gpi_cb_data) = 0;
    virtual GpiCbHdl *register_readonly_callback(int (*gpi_function)(void *),
                                                 void *gpi_cb_data) = 0;
    virtual GpiCbHdl *register_nexttime_callback(int (*gpi_function)(void *),
                                                 void *gpi_cb_data) = 0;
    virtual GpiCbHdl *register_readwrite_callback(int (*gpi_function)(void *),
                                                  void *gpi_cb_data) = 0;
    virtual GpiCbHdl *register_start_of_sim_time_callback(
        int (*cb_func)(void *), void *cb_data) = 0;
    virtual GpiCbHdl *register_end_of_sim_time_callback(int (*cb_func)(void *),
                                                        void *cb_data) = 0;

  private:
    std::string m_name;
};

/* Called from implementation layers back up the stack */
GPI_EXPORT int gpi_register_impl(GpiImplInterface *func_tbl);

// This is still exposed to the implementation layers for ensuring end of sim
// callbacks are always called.
GPI_EXPORT void gpi_end_of_sim_time();

GPI_EXPORT void gpi_entry_point();
GPI_EXPORT void gpi_finalize();
GPI_EXPORT bool gpi_is_finalizing();
GPI_EXPORT void gpi_init_logging_and_debug();
GPI_EXPORT void gpi_end_sim();

#define GPI_TO_USER_CB(impl) LOG_TRACE("[ " xstr(impl) " ] => User Callback")

#define USER_CB_TO_GPI(impl) LOG_TRACE("User Callback => [ " xstr(impl) " ]")

#define SIM_TO_GPI(impl, ptr, cb_reason) \
    LOG_TRACE("Sim => [ " xstr(impl) " %p for %s ]", ptr, cb_reason)

#define GPI_TO_SIM(impl, ptr) LOG_TRACE("[ " xstr(impl) " %p ] => Sim", ptr);

typedef void (*layer_entry_func)();

/* Use this macro in an implementation layer to define an entry point */
#define GPI_ENTRY_POINT(NAME, func)                 \
    extern "C" {                                    \
    COCOTB_EXPORT void GPI_IMPL_ENTRY() { func(); } \
    }

#endif /* COCOTB_GPI_PRIV_H_ */
