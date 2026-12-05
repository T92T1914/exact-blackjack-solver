# The optional compiled core of exact-blackjack-solver.
#
# Build and install it into the environment that already holds the package:
#
#     python -m pip install ./compiled_core
#
# It needs a C++17 compiler. The package itself never needs one, and bj runs
# the same without this module.
cmake_minimum_required(VERSION 3.15...3.31)
project(${SKBUILD_PROJECT_NAME} LANGUAGES CXX)

find_package(Python 3.11
  REQUIRED COMPONENTS Interpreter Development.Module
  OPTIONAL_COMPONENTS Development.SABIModule)
find_package(nanobind CONFIG REQUIRED)

nanobind_add_module(_bj_compiled_core STABLE_ABI
  src/module.cpp src/dealer.cpp src/player.cpp src/kept.cpp)
target_compile_features(_bj_compiled_core PRIVATE cxx_std_17)

# The agreement tests expect the same rounding as Python's floats, one
# multiply and one add per step. Keep compilers from fusing them.
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(_bj_compiled_core PRIVATE -ffp-contract=off)
elseif(MSVC)
  target_compile_options(_bj_compiled_core PRIVATE /fp:precise)
endif()

install(TARGETS _bj_compiled_core LIBRARY DESTINATION .)
