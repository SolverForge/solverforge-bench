# The optimaru engine for the benchmark's native optimaru adapters.
#
# OPTIMARU_ROOT is the unpacked open-source sdist of one pinned optimaru
# release (the Makefile downloads it from PyPI and checks its SHA-256). The
# adapters compile the engine and the use-case sources from that tree, so a
# run always measures the Apache-2.0 code of the pinned release, solving on
# this machine; nothing here can reach the optimaru hosted API.

if(NOT OPTIMARU_ROOT)
  message(FATAL_ERROR "OPTIMARU_ROOT must name the unpacked optimaru sdist")
endif()
if(NOT EXISTS "${OPTIMARU_ROOT}/core/optimaru/solver.hpp")
  message(FATAL_ERROR "${OPTIMARU_ROOT} holds no optimaru engine (core/optimaru/solver.hpp)")
endif()

file(STRINGS "${OPTIMARU_ROOT}/PKG-INFO" _optimaru_version_line REGEX "^Version: ")
string(REGEX REPLACE "^Version: " "" OPTIMARU_VERSION "${_optimaru_version_line}")
if(NOT OPTIMARU_VERSION)
  message(FATAL_ERROR "no Version: line in ${OPTIMARU_ROOT}/PKG-INFO")
endif()

find_package(Threads REQUIRED)
find_package(Boost 1.75 REQUIRED)

if(NOT TARGET optimaru_engine)
  add_library(optimaru_engine INTERFACE)
  target_include_directories(optimaru_engine SYSTEM INTERFACE "${OPTIMARU_ROOT}/core")
  target_compile_features(optimaru_engine INTERFACE cxx_std_17)
  target_compile_definitions(optimaru_engine INTERFACE OPTIMARU_ENGINE_VERSION="${OPTIMARU_VERSION}")
  target_link_libraries(optimaru_engine INTERFACE Threads::Threads Boost::headers)
endif()

# One use case's C++ library: every .cpp under optimaru/<use_case>/cpp/<ns>/,
# the same source set optimaru's setup.py compiles into the Python extension
# (bindings.cpp and the cpp/main.cpp demo left out).
function(optimaru_use_case target use_case ns)
  set(_cpp "${OPTIMARU_ROOT}/optimaru/${use_case}/cpp")
  file(GLOB_RECURSE _sources CONFIGURE_DEPENDS "${_cpp}/${ns}/*.cpp")
  if(NOT _sources)
    message(FATAL_ERROR "no C++ sources under ${_cpp}/${ns}")
  endif()
  add_library(${target} STATIC ${_sources})
  target_include_directories(${target} SYSTEM PUBLIC "${_cpp}")
  target_link_libraries(${target} PUBLIC optimaru_engine)
endfunction()
