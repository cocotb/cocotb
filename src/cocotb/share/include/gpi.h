// Copyright cocotb contributors
// Copyright (c) 2013, 2018 Potential Ventures Ltd
// Copyright (c) 2013 SolarFlare Communications Inc
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

#ifndef COCOTB_GPI_H_
#define COCOTB_GPI_H_

/** @file gpi.h

Generic Procedural Interface
============================

This header file defines the GPI to interface with any simulator that supports
VPI, VHPI, or FLI.

Implementations need to implement the underlying functions in `gpi_priv.h`.
The functions are essentially a limited subset of VPI/VHPI/FLI.

Implementation-specific notes
-----------------------------

By amazing coincidence, VPI and VHPI are strikingly similar which is obviously
reflected by this header file. Unfortunately, this means that proprietary,
non-standard, less featured language interfaces (for example Mentor FLI) may
have to resort to some hackery.

Because of the lack of ability to register a callback on event change using the
FLI, we have to create a process with the signal on the sensitivity list to
imitate a callback.
*/

#include <exports.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef GPI_EXPORTS
#define GPI_EXPORT COCOTB_EXPORT
#else
#define GPI_EXPORT COCOTB_IMPORT
#endif

/*
 * Declare the handle types.
 *
 * We want these handles to be opaque pointers, since their layout is not
 * exposed to C. We do this by using incomplete types. The assumption being
 * made here is that `sizeof(some_cpp_class*) == sizeof(some_c_struct*)`, which
 * is true on all reasonable platforms.
 */
#ifdef __cplusplus
/* In C++, we use forward-declarations of the types in gpi_priv.h as our
 * incomplete types, as this avoids the need for any casting in GpiCommon.cpp.
 */
class GpiObjHdl;
class GpiCbHdl;
class GpiIterator;
typedef GpiObjHdl *gpi_sim_hdl;
typedef GpiCbHdl *gpi_cb_hdl;
typedef GpiIterator *gpi_iterator_hdl;
#else
/* In C, we declare some incomplete struct types that we never complete.
 * The names of these are irrelevant, but for simplicity they match the C++
 * names.
 */
struct GpiObjHdl;
struct GpiCbHdl;
struct GpiIterator;

/** Handle to simulation object, such as a signal. */
typedef struct GpiObjHdl *gpi_sim_hdl;

/** Handle to callback object. */
typedef struct GpiCbHdl *gpi_cb_hdl;

/** Handle to iterator object.
 *
 * Used to iterate over child handles of a smulation object.
 */
typedef struct GpiIterator *gpi_iterator_hdl;
#endif

#ifdef __cplusplus
extern "C" {
#endif

/** @defgroup SimIntf Simulator Control and Interrogation
 * These functions are for controlling and querying
 * simulator state and information.
 * @{
 */

/** Check if there is a registered GPI implementation.
 *
 * Useful for checking if a simulator is running.
 *
 * @return `1` if there is a registered GPI implementation, `0` otherwise.
 */
GPI_EXPORT bool gpi_has_registered_impl(void);

/** Initialize the GPI and load the implementations listed in GPI_IMPL.
 *
 * This is an entry point for `libcocotb_bootstrap`.
 *
 * @return `0` if initialization completed successfully, or `1` if no GPI
 * implementation was registered.
 */
GPI_EXPORT int gpi_initialize(void);

/** Stop the simulation after control returns to the GPI. */
GPI_EXPORT void gpi_finish(void);

/** Get the simulation time as two 32-bit uints.
 *
 * The value is in default simulation time units,
 * which can be retrieved with @ref gpi_get_sim_precision.
 *
 * @param high  Location to return high bits of current simulation time.
 * @param low   Location to return low bits of current simulation time.
 */
GPI_EXPORT void gpi_get_sim_time(uint32_t *high, uint32_t *low);

/** Get the simulation time precision.
 *
 * @param precision  Location to return time precision.
 *                   The value is scientific notation in terms of seconds.
 *                   So a value of `-9` is nanosecond precision.
 */
GPI_EXPORT void gpi_get_sim_precision(int32_t *precision);

/** Get the running simulator product information.
 *
 * @return The simulator product string.
 */
GPI_EXPORT const char *gpi_get_simulator_product(void);

/** Get the running simulator version string.
 *
 * @return The simulator version string.
 */
GPI_EXPORT const char *gpi_get_simulator_version(void);

/** Return the arguments to the simulator executable call.
 *
 * @param argc  Pointer to store argument count.
 * @param argv  Pointer to store argument values.
 * @return      Zero on success, non-zero on failure.
 */
GPI_EXPORT int gpi_get_simulator_args(int *argc, char const *const **argv);

/** @} */  // End of group SimIntf

/** @defgroup ObjQuery Simulation Object Query
 * These functions are for getting handles to simulation objects.
 * @{
 */

/** Object discovery method when searching by name. */
typedef enum gpi_discovery_e {
    GPI_AUTO = 0,
    GPI_NATIVE = 1,
} gpi_discovery;

/** Get a handle to the root simulation object.
 *
 * @param name  Name of the root object, or `NULL`.
 * @return      Handle to simulation object or `NULL` if not found.
 */
GPI_EXPORT gpi_sim_hdl gpi_get_root_handle(const char *name);

/** Get a handle to a child simulation object by its name.
 *
 * @param parent            Parent object handle.
 * @param name              Name of the child object.
 *                          This should not be a path,
 *                          but only the name of a direct child object.
 * @param discovery_method  Object discovery method.
 * @return                  Handle to simulation object or `NULL` if not found.
 */
GPI_EXPORT gpi_sim_hdl gpi_get_handle_by_name(gpi_sim_hdl parent,
                                              const char *name,
                                              gpi_discovery discovery_method);

/** Get a handle to a child simulation object by its index.
 *
 * @param parent    Parent indexable object handle.
 * @param index     Index of the child object.
 * @return          Handle to simulation object or `NULL` if not found.
 */
GPI_EXPORT gpi_sim_hdl gpi_get_handle_by_index(gpi_sim_hdl parent,
                                               int32_t index);

/** @} */  // End of group ObjQuery

/** @defgroup ObjProps General Object Properties
 * These functions are for getting and setting properties of a simulation
 * object.
 * @{
 */

/** GPI simulation object types. */
// Note these are strikingly similar to the VPI types...
typedef enum gpi_objtype_e {
    GPI_UNKNOWN = 0,
    GPI_MEMORY = 1,
    GPI_MODULE = 2,
    // GPI_NET = 3,  // Deprecated
    // GPI_PARAMETER = 4,  // Deprecated
    // GPI_REGISTER = 5,  // Deprecated
    GPI_ARRAY = 6,
    GPI_ENUM = 7,
    GPI_STRUCTURE = 8,
    GPI_REAL = 9,
    GPI_INTEGER = 10,
    GPI_STRING = 11,
    GPI_FIXED_STRING = 12,
    GPI_GENARRAY = 13,
    GPI_PACKAGE = 14,
    GPI_PACKED_ARRAY = 15,
    GPI_LOGIC = 16,
    GPI_LOGIC_ARRAY = 17,
    GPI_PACKED_STRUCT = 18,
    GPI_PACKED_UNION = 19,
} gpi_objtype;

/** Direction of range constraint of an object. */
typedef enum gpi_range_dir_e {
    GPI_RANGE_DOWN = -1,
    GPI_RANGE_NO_DIR = 0,
    GPI_RANGE_UP = 1,
} gpi_range_dir;

/** @return The @ref gpi_objtype "type" of the simulation object. */
GPI_EXPORT gpi_objtype gpi_get_object_type(gpi_sim_hdl obj_hdl);

/** @return Definition name of the simulation object. */
GPI_EXPORT const char *gpi_get_definition_name(gpi_sim_hdl obj_hdl);

/** @return Definition file of the simulation object. */
GPI_EXPORT const char *gpi_get_definition_file(gpi_sim_hdl obj_hdl);

/** @return The number of objects in the collection of the handle. */
GPI_EXPORT int gpi_get_num_elems(gpi_sim_hdl gpi_sim_hdl);

/** @return The left side of the range constraint. */
GPI_EXPORT int gpi_get_range_left(gpi_sim_hdl gpi_sim_hdl);

/** @return The right side of the range constraint. */
GPI_EXPORT int gpi_get_range_right(gpi_sim_hdl gpi_sim_hdl);

/** @return The direction of the range constraint:
 *         `+1` for ascending, `-1` for descending, `0` for undefined.
 */
GPI_EXPORT gpi_range_dir gpi_get_range_dir(gpi_sim_hdl gpi_sim_hdl);

/** Determine whether an object value is constant (parameters / generics etc).
 *
 * @return `1` if the object value is constant, `0` otherwise.
 */
GPI_EXPORT int gpi_is_constant(gpi_sim_hdl obj_hdl);

/** Determine whether an object is indexable.
 *
 * An object is indexable when it has an outer dimension whose elements can be
 * retrieved with gpi_get_handle_by_index().
 *
 * @return `1` if the object is indexable, `0` otherwise.
 */
GPI_EXPORT int gpi_is_indexable(gpi_sim_hdl obj_hdl);

/** Determine whether integer object is signed.
 *
 * @return `1` if the integer object is signed, `0` if unsigned, `-1` if unknown
 * or not applicable.
 */
GPI_EXPORT int gpi_is_signed(gpi_sim_hdl obj_hdl);

/** @} */  // End of group ObjProps

/** @defgroup SigProps Signal Object Properties
 * These functions are for getting and setting properties of a signal object.
 * @{
 */

/** Action to use when setting object value. */
typedef enum gpi_set_action_e {
    GPI_DEPOSIT = 0,
    GPI_FORCE = 1,
    GPI_RELEASE = 2,
    GPI_NO_DELAY = 3,
} gpi_set_action;

// Getting properties

/** Get signal object value as a binary string.
 * @param sig_hdl   Signal object handle.
 * @return          Object value.
 */
GPI_EXPORT const char *gpi_get_signal_value_binstr(gpi_sim_hdl sig_hdl);

/** Get signal object value as a byte array.
 * @param sig_hdl   Signal object handle.
 * @return          Object value. Null-terminated byte array.
 */
GPI_EXPORT const char *gpi_get_signal_value_str(gpi_sim_hdl sig_hdl);

/** Get signal object value as a real.
 * @param sig_hdl   Signal object handle.
 * @return          Object value.
 */
GPI_EXPORT double gpi_get_signal_value_real(gpi_sim_hdl sig_hdl);

/** Get signal object value as a long.
 * @param sig_hdl   Signal object handle.
 * @return          Object value.
 */
GPI_EXPORT long gpi_get_signal_value_long(gpi_sim_hdl sig_hdl);

/** Get signal object value as little-endian 32-bit aval/bval word arrays.
 *
 * Bit k (0 = LSB) is encoded by `(bval[k/32] >> (k%32)) & 1` and
 * `(aval[k/32] >> (k%32)) & 1`: `(0,0)='0'`, `(0,1)='1'`, `(1,0)='Z'`,
 * `(1,1)='X'`. Unused upper bits in the top word are zeroed.
 *
 * @param sig_hdl   Signal object handle.
 * @param aval      Output buffer of at least `num_words` 32-bit words.
 * @param bval      Output buffer of at least `num_words` 32-bit words.
 * @param num_words Number of 32-bit words in `aval` and `bval`.
 * @return          `0` if 2-state (all `bval == 0`), `1` if 4-state
 *                  (any `bval != 0`), or `-1` if unsupported or on error.
 */
GPI_EXPORT int gpi_get_signal_value_vec(gpi_sim_hdl sig_hdl, uint32_t *aval,
                                        uint32_t *bval, size_t num_words);

/** Get signal object name.
 * @param sig_hdl   Signal object handle.
 * @return          Object name.
 */
GPI_EXPORT const char *gpi_get_signal_name_str(gpi_sim_hdl sig_hdl);

/** Get signal object's fully-qualified name.
 * @param sig_hdl   Signal object handle.
 * @return          Fully-qualified object name.
 */
GPI_EXPORT const char *gpi_get_signal_fullname_str(gpi_sim_hdl sig_hdl);

/** Get the actual object reached through a reference.
 *
 * If the object was created by resolving a reference (e.g. an interface
 * passed through a module port), this returns the referenced object with
 * its own name, full name, and bounds.
 *
 * The object's name and full name retain the reference's name and path.
 * The reference and its target are separate GPI objects using the same
 * underlying simulator object for operations.
 *
 * @param obj_hdl   Object handle.
 * @return          Actual object handle, or NULL if the object is not a
 *                  reference or its actual object cannot be obtained.
 */
GPI_EXPORT gpi_sim_hdl gpi_get_actual(gpi_sim_hdl obj_hdl);

/** Get signal object type as a string.
 * @param sig_hdl   Signal object handle.
 * @return          Object type as a string.
 */
GPI_EXPORT const char *gpi_get_signal_type_str(gpi_sim_hdl sig_hdl);

// Setting properties

/** Set signal object value with a real.
 * @param sig_hdl   Signal object handle.
 * @param value     Object value.
 * @param action    Action to use.
 */
GPI_EXPORT void gpi_set_signal_value_real(gpi_sim_hdl sig_hdl, double value,
                                          gpi_set_action action);

/** Set signal object value with an int.
 * @param sig_hdl   Signal object handle.
 * @param value     Object value.
 * @param action    Action to use.
 */
GPI_EXPORT void gpi_set_signal_value_int(gpi_sim_hdl sig_hdl, int32_t value,
                                         gpi_set_action action);

/** Set signal object value with a binary string.
 * @param sig_hdl   Signal object handle.
 * @param str       Object value. Null-terminated string of binary characters
 *                  in [`1`, `0`, `x`, `z`].
 * @param action    Action to use.
 */
GPI_EXPORT void gpi_set_signal_value_binstr(gpi_sim_hdl sig_hdl,
                                            const char *str,
                                            gpi_set_action action);

/** Set signal object value with a byte array.
 * @param sig_hdl   Signal object handle.
 * @param str       Object value. Null-terminated byte array.
 * @param action    Action to use.
 */
GPI_EXPORT void gpi_set_signal_value_str(gpi_sim_hdl sig_hdl, const char *str,
                                         gpi_set_action action);

/** Set signal object value from little-endian 32-bit aval/bval word arrays.
 *
 * @param sig_hdl   Signal object handle.
 * @param aval      Input buffer of `num_words` 32-bit words for a-values.
 * @param bval      Optional input buffer of `num_words` 32-bit words for
 *                  b-values, or `NULL` for all-zero (2-state) b-values.
 * @param num_words Number of 32-bit words.
 * @param action    Action to use.
 * @return          `0` on success, `-1` if unsupported or on error.
 */
GPI_EXPORT int gpi_set_signal_value_vec(gpi_sim_hdl sig_hdl,
                                        const uint32_t *aval,
                                        const uint32_t *bval, size_t num_words,
                                        gpi_set_action action);

/** @} */  // End of group SigProps

/** @defgroup HandleIteration Simulation Object Iteration
 * These functions are for iterating over simulation object handles
 * to discover child objects.
 * @{
 */

/** Types of child objects to search for when iterating. */
typedef enum gpi_iterator_sel_e {
    GPI_OBJECTS = 1,
    GPI_DRIVERS = 2,
    GPI_LOADS = 3,
    GPI_PACKAGE_SCOPES = 4,
    GPI_ROOTS = 5,
} gpi_iterator_sel;

/** Start iteration on a simulation object.
 *
 * Unlike `vpi_iterate()` the iterator handle may only be `NULL` if the `type`
 * is not supported. If no objects of the requested type are found, an empty
 * iterator is returned.
 * @param base  Simulation object to iterate over.
 * @param type  Iteration type.
 * @return      An iterator handle which can then be used with @ref gpi_next.
 */
GPI_EXPORT gpi_iterator_hdl gpi_iterate(gpi_sim_hdl base,
                                        gpi_iterator_sel type);

/** Get next object in iteration.
 *
 * Like `vpi_scan()`, the iterator is freed when this returns `NULL` and must
 * not be used again.
 * @param iterator  Iterator handle.
 * @return          Object handle, or `NULL` when there are no more objects.
 */
GPI_EXPORT gpi_sim_hdl gpi_next(gpi_iterator_hdl iterator);

/** Free an iterator that was abandoned before @ref gpi_next returned `NULL`.
 *
 * @param iterator  Iterator handle.
 */
GPI_EXPORT void gpi_free_iterator(gpi_iterator_hdl iterator);

/** @} */  // End of group HandleIteration

/** @defgroup SimCallbacks Simulation Callbacks
 * These functions are for registering and controlling callbacks.
 * @{
 */

/** Type of value change to match when registering for callback. */
typedef enum gpi_edge_e {
    GPI_VALUE_CHANGE,
    GPI_RISING,
    GPI_FALLING,
} gpi_edge;

/** Register a timed callback.
 *
 * @param gpi_function  Callback function pointer.
 * @param gpi_cb_data   Pointer to user data to be passed to callback function.
 * @param time          Time delay in simulation time units.
 * @return              Handle to callback object.
 */
GPI_EXPORT gpi_cb_hdl gpi_register_timed_callback(int (*gpi_function)(void *),
                                                  void *gpi_cb_data,
                                                  uint64_t time);

/** Register a value change callback.
 *
 * @param gpi_function  Callback function pointer.
 * @param gpi_cb_data   Pointer to user data to be passed to callback function.
 * @param sig_hdl       Simulation object to monitor for value change.
 * @param edge          Type of value change to monitor for.
 * @return              Handle to callback object.
 */
GPI_EXPORT gpi_cb_hdl gpi_register_value_change_callback(
    int (*gpi_function)(void *), void *gpi_cb_data, gpi_sim_hdl sig_hdl,
    gpi_edge edge);

/** Register a readonly simulation phase callback.
 *
 * Callback will be called when simulation next enters the readonly phase.
 * @param gpi_function  Callback function pointer.
 * @param gpi_cb_data   Pointer to user data to be passed to callback function.
 * @return              Handle to callback object.
 */
GPI_EXPORT gpi_cb_hdl
gpi_register_readonly_callback(int (*gpi_function)(void *), void *gpi_cb_data);

/** Register a next timestep simulation phase callback.
 *
 * Callback will be called when simulation next enters the next timestep.
 * @param gpi_function  Callback function pointer.
 * @param gpi_cb_data   Pointer to user data to be passed to callback function.
 * @return              Handle to callback object.
 */
GPI_EXPORT gpi_cb_hdl
gpi_register_nexttime_callback(int (*gpi_function)(void *), void *gpi_cb_data);

/** Register a readwrite simulation phase callback.
 *
 * Callback will be called when simulation next enters the readwrite phase.
 * @param gpi_function  Callback function pointer.
 * @param gpi_cb_data   Pointer to user data to be passed to callback function.
 * @return              Handle to callback object.
 */
GPI_EXPORT gpi_cb_hdl
gpi_register_readwrite_callback(int (*gpi_function)(void *), void *gpi_cb_data);

/** Register a callback to run at the start of simulation time.
 *
 * @param cb        Callback function pointer.
 * @param cb_data   Pointer to user data to be passed to callback function.
 * @return          Handle to callback object.
 */
GPI_EXPORT gpi_cb_hdl gpi_register_start_of_sim_time_callback(int (*cb)(void *),
                                                              void *cb_data);

/** Register a callback to run at the end of simulation time.
 *
 * @param cb        Callback function pointer.
 * @param cb_data   Pointer to user data to be passed to callback function.
 * @return          Handle to callback object.
 */
GPI_EXPORT gpi_cb_hdl gpi_register_end_of_sim_time_callback(int (*cb)(void *),
                                                            void *cb_data);

/** Type of a GPI finalization callback.
 *
 * @param cb_data   Pointer to user data to be passed to callback function.
 */
typedef void (*gpi_finalize_callback)(void *cb_data);

/** Register a callback to run just before the GPI terminates.
 *
 * @param cb        Callback function pointer.
 * @param cb_data   Pointer to user data to be passed to callback function.
 * @return          Handle to callback object.
 */
GPI_EXPORT int gpi_register_finalize_callback(gpi_finalize_callback cb,
                                              void *cb_data);

/** Remove callback.
 *
 * The callback will not fire after this function is called.
 * The handle is no longer valid if this function succeeds.
 *
 * @param cb_hdl    The handle to the callback to remove.
 * @return          `0` on successful removal, `1` otherwise.
 */
GPI_EXPORT int gpi_remove_cb(gpi_cb_hdl cb_hdl);

/** Retrieve user callback information from callback handle.
 *
 * This function cannot fail.
 *
 * @param cb_hdl    The handle to the callback.
 * @param cb_func   Where the user callback function should be placed.
 * @param cb_data   Where the user callback function data should be placed.
 */
GPI_EXPORT void gpi_get_cb_info(gpi_cb_hdl cb_hdl, int (**cb_func)(void *),
                                void **cb_data);

/** @} */  // End of group SimCallbacks

/** @defgroup Logging GPI Logging Dependency Injection
 * These functions are for registering logging implementations into the GPI for
 * its logging.
 * @{
 */

/** Named logging level
 *
 *  The native logger only logs level names at these log level values.
 *  They were specifically chosen to align with the default level values in the
 *  Python logging module. Implementers of custom loggers should emit human
 *  readable level names for these value, but may support other values.
 */
enum gpi_log_level {
    GPI_NOTSET = 0,  ///< Lets the parent logger in the hierarchy decide the
                     ///< effective log level. By default this behaves like
                     ///< `INFO`.
    GPI_TRACE = 5,   ///< Prints `TRACE` by default. Information about execution
                     ///< of simulator callbacks and Python/simulator contexts.
    GPI_DEBUG = 10,  ///< Prints `DEBUG` by default. Verbose information, useful
                     ///< for debugging.
    GPI_INFO = 20,   ///< Prints `INFO` by default. Information about major
                     ///< events in the current program.
    GPI_WARNING = 30,  ///< Prints `WARN` by default. Encountered a recoverable
                       ///< bug, or information about surprising behavior.
    GPI_ERROR = 40,    ///< Prints `ERROR` by default. An unrecoverable error.
    GPI_CRITICAL = 50  ///< Prints `CRITICAL` by default. An unrecoverable
                       ///< error, to be followed by immediate simulator
                       ///< shutdown.
};

/** Type of a logger handler function.
 * @param userdata  Private implementation data registered with this function
 * @param name      Name of the logger
 * @param level     Level at which to log the message
 * @param pathname  Name of the file where the call site is located
 * @param funcname  Name of the function where the call site is located
 * @param lineno    Line number of the call site
 * @param msg       The message to log, uses C-sprintf-style format specifier
 * @param args      Additional arguments; formatted and inserted in message
 *                  according to format specifier in msg argument
 */
typedef void (*gpi_log_handler_ftype)(void *userdata, const char *name,
                                      enum gpi_log_level level,
                                      const char *pathname,
                                      const char *funcname, long lineno,
                                      const char *msg, va_list args);

/** Type of a log level enabled handler function.
 * @param userdata  Private implementation data registered with this function
 * @param name      Name of the logger
 * @param level     Level at which to log the message
 * @return          True if the logger is enabled at the given log level
 */
typedef bool (*gpi_log_level_enabled_handler_ftype)(void *userdata,
                                                    const char *name,
                                                    enum gpi_log_level level);

/** Retrieve the current log handler.
 * @param handler           Location to return current log handler function.
 * @param log_level_enabled Location to return current log level enabled handler
 *                          function.
 * @param userdata          Location to return log handler userdata.
 */
GPI_EXPORT void gpi_get_log_handler(
    gpi_log_handler_ftype *handler,
    gpi_log_level_enabled_handler_ftype *log_level_enabled, void **userdata);

/** Set custom log handler
 * @param handler           Logger handler function.
 * @param log_level_enabled Log level enabled handler function.
 * @param userdata          Data passed to the above functions.
 */
GPI_EXPORT void gpi_set_log_handler(
    gpi_log_handler_ftype handler,
    gpi_log_level_enabled_handler_ftype log_level_enabled, void *userdata);

/** Set minimum logging level of the native logger.
 *
 * If a logging request occurs where the logging level is lower than the level
 * set by this function, it is not logged. Only affects the native logger.
 * @param level     Logging level
 * @return          Previous logging level
 */
GPI_EXPORT int gpi_native_logger_set_level(enum gpi_log_level level);

/** @} */  // End of group Logging

#ifdef __cplusplus
}
#endif

#endif /* COCOTB_GPI_H_ */
