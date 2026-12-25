# The optional compiled core of exact-blackjack-solver.
#
# Build and install it into the environment that already holds the package:
#
#     python -m pip install ./compiled_core
#
# It needs a C++17 compiler. The package itself never needs one, and bj runs
# the same without this module.
#
# The core's arithmetic is the static library bj_core. The Python module links
# it, and is built only under scikit-build-core, which defines SKBUILD. The
# native timing harness links it too, behind BJ_BUILD_LATENCY, with no Python
# in the build at all:
#
#     cmake -S compiled_core -B build/latency -DBJ_BUILD_LATENCY=ON
#     cmake --build build/latency --target bj_latency
#
# See compiled_core/latency/bj_latency.cpp for its plans.
cmake_minimum_required(VERSION 3.15...3.31)
if(NOT DEFINED SKBUILD_PROJECT_NAME)
  set(SKBUILD_PROJECT_NAME bj_compiled_core)
endif()
project(${SKBUILD_PROJECT_NAME} LANGUAGES CXX)

option(BJ_BUILD_LATENCY "Build the native timing harness bj_latency" OFF)
option(BJ_CORE_SIZE_FLAGS "Compile bj_core to favor small code" ON)

# A build outside scikit-build-core with no type named is optimized, so the
# harness does not time an unoptimized core by accident. Generators with
# several configurations, such as Visual Studio, take --config instead.
if(NOT SKBUILD AND NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

add_library(bj_core STATIC src/dealer.cpp src/player.cpp src/kept.cpp)
target_include_directories(bj_core PUBLIC src)
target_compile_features(bj_core PUBLIC cxx_std_17)
# The module is a shared library, so the code it links must be position
# independent. Before the split these sources were compiled inside the
# nanobind_add_module target, which in nanobind 3.1.0, the version the saved
# runs record, hides symbols, optimizes for size in every configuration but
# Debug and turns the stack protector off in Release and MinSizeRel. The library keeps those flags, so the module runs the same code
# as before and the harness times that code. BJ_CORE_SIZE_FLAGS=OFF leaves out
# the size flag alone, so the harness can time what that flag costs.
set_target_properties(bj_core PROPERTIES
  POSITION_INDEPENDENT_CODE ON
  CXX_VISIBILITY_PRESET hidden)
set(BJ_SIZE_CONFIGS "$<OR:$<CONFIG:Release>,$<CONFIG:MinSizeRel>,$<CONFIG:RelWithDebInfo>>")
set(BJ_UNPROTECTED_CONFIGS "$<OR:$<CONFIG:Release>,$<CONFIG:MinSizeRel>>")
if(MSVC)
  set(BJ_SIZE_OPTION "$<${BJ_SIZE_CONFIGS}:/Os>")
  set(BJ_UNPROTECTED_OPTION "$<${BJ_UNPROTECTED_CONFIGS}:/GS->")
else()
  set(BJ_SIZE_OPTION "$<${BJ_SIZE_CONFIGS}:-Os>")
  set(BJ_UNPROTECTED_OPTION "$<${BJ_UNPROTECTED_CONFIGS}:-fno-stack-protector>")
endif()
if(NOT BJ_CORE_SIZE_FLAGS)
  set(BJ_SIZE_OPTION "")
endif()
target_compile_options(bj_core PRIVATE ${BJ_SIZE_OPTION} ${BJ_UNPROTECTED_OPTION})

# The agreement tests expect the same rounding as Python's floats, one
# multiply and one add per step. Keep compilers from fusing them, in the core
# and in everything that links it, as the module was built before the split.
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(bj_core PUBLIC -ffp-contract=off)
elseif(MSVC)
  target_compile_options(bj_core PUBLIC /fp:precise)
endif()

if(SKBUILD)
  find_package(Python 3.11
    REQUIRED COMPONENTS Interpreter Development.Module
    OPTIONAL_COMPONENTS Development.SABIModule)
  find_package(nanobind CONFIG REQUIRED)

  nanobind_add_module(_bj_compiled_core STABLE_ABI src/module.cpp)
  target_link_libraries(_bj_compiled_core PRIVATE bj_core)
  install(TARGETS _bj_compiled_core LIBRARY DESTINATION .)
endif()

if(BJ_BUILD_LATENCY)
  add_executable(bj_latency
    latency/bj_latency.cpp latency/machine.cpp latency/plateaus.cpp
    latency/reference.cpp latency/steps.cpp)
  target_link_libraries(bj_latency PRIVATE bj_core)
  # The steps of a lookup that the harness times alone include the core's own
  # search, so they get the size and stack protector options of the core.
  set_source_files_properties(latency/steps.cpp PROPERTIES
    COMPILE_OPTIONS "${BJ_SIZE_OPTION};${BJ_UNPROTECTED_OPTION}")
  # What the harness reports about its own build: the configuration, the
  # flags of that configuration, the options the core was compiled with, and
  # where the reference values are unless --reference names another file.
  file(GENERATE
    OUTPUT ${CMAKE_CURRENT_BINARY_DIR}/latency-$<CONFIG>/bj_latency_build.hpp
    CONTENT "#pragma once
#define BJ_BUILD_CONFIG \"$<CONFIG>\"
#define BJ_CXX_FLAGS \"${CMAKE_CXX_FLAGS} $<$<CONFIG:Release>:${CMAKE_CXX_FLAGS_RELEASE}>$<$<CONFIG:Debug>:${CMAKE_CXX_FLAGS_DEBUG}>$<$<CONFIG:RelWithDebInfo>:${CMAKE_CXX_FLAGS_RELWITHDEBINFO}>$<$<CONFIG:MinSizeRel>:${CMAKE_CXX_FLAGS_MINSIZEREL}>\"
#define BJ_CORE_OPTIONS \"$<JOIN:$<TARGET_PROPERTY:bj_core,COMPILE_OPTIONS>, >\"
#define BJ_LATENCY_REFERENCE \"${CMAKE_CURRENT_SOURCE_DIR}/latency/reference.txt\"
")
  target_include_directories(bj_latency PRIVATE
    ${CMAKE_CURRENT_BINARY_DIR}/latency-$<CONFIG> latency)
endif()
