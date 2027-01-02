# Builds the C++ parts. By hand: tools/check cpp. A wheel holds only the guard, and the page built before: tools/wheels.
cmake_minimum_required(VERSION 3.22)
project(hexodus LANGUAGES CXX)

option(HEXODUS_WHEEL "Only the guard, for the Python package" OFF)
option(HEXODUS_SANITIZE "Address and undefined behavior sanitizers" OFF)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()

# Every target of ours links this: warnings, sanitizers, contracts/errors.hpp, the release number.
file(STRINGS pyproject.toml version_line REGEX "^version = \"[0-9.]+\"$")
string(REGEX REPLACE ".*\"(.+)\"" "\\1" HEXODUS_VERSION "${version_line}")
add_library(hexodus_common INTERFACE)
target_include_directories(hexodus_common INTERFACE ${CMAKE_CURRENT_SOURCE_DIR}/contracts)
target_compile_options(hexodus_common INTERFACE -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Werror)
target_compile_definitions(hexodus_common INTERFACE HEXODUS_ROOT="${CMAKE_CURRENT_SOURCE_DIR}"
  HEXODUS_VERSION="${HEXODUS_VERSION}")
if(HEXODUS_SANITIZE)
  add_compile_options(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
  add_link_options(-fsanitize=address,undefined)
endif()

# third_party is not ours: no warnings from there.
add_library(hexodus_json INTERFACE)
target_include_directories(hexodus_json SYSTEM INTERFACE third_party/json)
add_library(hexodus_doctest INTERFACE)
target_include_directories(hexodus_doctest SYSTEM INTERFACE third_party/doctest)

if(HEXODUS_WHEEL)
  if(NOT EXISTS ${CMAKE_CURRENT_SOURCE_DIR}/page/dist/index.html)
    message(FATAL_ERROR "The page is not built, and a wheel without it would be of little use. Run: tools/wheels")
  endif()
  install(DIRECTORY page/dist/ DESTINATION hexodus_robot/page COMPONENT page)
  add_subdirectory(guard)
  return()
endif()

enable_testing()
add_subdirectory(tests/cpp)
if(NOT HEXODUS_SANITIZE)  # a sanitizer wants to be the first library itself
  add_subdirectory(tests/simulated_time)
endif()
foreach(part guard compute camera)
  if(EXISTS ${CMAKE_CURRENT_SOURCE_DIR}/${part}/CMakeLists.txt)
    add_subdirectory(${part})
  endif()
endforeach()
