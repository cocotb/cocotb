// Copyright cocotb contributors
// Copyright (c) 2013 Potential Ventures Ltd
// Copyright (c) 2013 SolarFlare Communications Inc
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

#include "./dynload.hpp"

#include <cstdio>

#ifdef _WIN32
#include <windows.h>

#include <memory>
#include <string>

static std::string win32_error_message(DWORD error) {
    LPWSTR buffer = nullptr;
    const auto length = FormatMessageW(
        FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_ALLOCATE_BUFFER |
            FORMAT_MESSAGE_IGNORE_INSERTS,
        nullptr, error, MAKELANGID(LANG_NEUTRAL, SUBLANG_SYS_DEFAULT),
        reinterpret_cast<LPWSTR>(&buffer), 0, nullptr);
    const std::unique_ptr<wchar_t, decltype(&LocalFree)> message(buffer,
                                                                 LocalFree);
    if (length) {
        const auto chars = static_cast<int>(length);
        const int bytes =
            WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, buffer, chars,
                                nullptr, 0, nullptr, nullptr);
        if (bytes > 0) {
            std::string utf8(bytes, '\0');
            if (WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, buffer,
                                    chars, utf8.data(), bytes, nullptr,
                                    nullptr)) {
                // stderr already translates LF to CRLF on Windows.
                std::erase(utf8, '\r');
                const auto last = utf8.find_last_not_of(" \t\n");
                if (last != std::string::npos) {
                    utf8.resize(last + 1);
                    return utf8;
                }
            }
        }
    }
    return "Windows error " + std::to_string(error);
}

static void report_win32_loader_error(int line, const char *operation,
                                      const char *name) {
    const DWORD error = GetLastError();
    {
        const auto message = win32_error_message(error);
        fprintf(stderr, "[%s:%d]: %s '%s': %s\n", __FILE__, line, operation,
                name, message.c_str());
    }
    SetLastError(error);
}
#else
#include <dlfcn.h>
#endif

void *utils_dyn_open(const char *lib_name) {
    void *ret = NULL;
#ifdef _WIN32
    SetErrorMode(0);
    ret = static_cast<void *>(LoadLibrary(lib_name));
    if (!ret) {
        report_win32_loader_error(__LINE__, "Unable to open lib", lib_name);
    }
#else
    /* Clear status */
    dlerror();

    ret = dlopen(lib_name, RTLD_LAZY | RTLD_GLOBAL);
    if (!ret) {
        fprintf(stderr, "[%s:%d]: Unable to open lib '%s': %s\n", __FILE__,
                __LINE__, lib_name, dlerror());
    }
#endif
    return ret;
}

void *utils_dyn_sym(void *handle, const char *sym_name) {
    void *entry_point;
#ifdef _WIN32
    entry_point = reinterpret_cast<void *>(
        GetProcAddress(static_cast<HMODULE>(handle), sym_name));
    if (!entry_point) {
        report_win32_loader_error(__LINE__, "Unable to find symbol", sym_name);
    }
#else
    entry_point = dlsym(handle, sym_name);
    if (!entry_point) {
        fprintf(stderr, "[%s:%d]: Unable to find symbol '%s': %s\n", __FILE__,
                __LINE__, sym_name, dlerror());
    }
#endif
    return entry_point;
}
