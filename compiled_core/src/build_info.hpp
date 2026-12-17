// The compiler a binary was built with, as one string, for the records that
// name it. The Python module and bj_latency both report it.
#pragma once

#define BJ_TEXT_(value) #value
#define BJ_TEXT(value) BJ_TEXT_(value)
// Clang comes first because clang-cl defines _MSC_VER too.
#if defined(__clang__)
#define BJ_COMPILER "Clang " __clang_version__
#elif defined(_MSC_VER)
#define BJ_COMPILER "MSVC " BJ_TEXT(_MSC_FULL_VER)
#elif defined(__GNUC__)
#define BJ_COMPILER "GCC " __VERSION__
#else
#define BJ_COMPILER "unknown"
#endif
