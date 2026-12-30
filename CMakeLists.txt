# Builds the C++ parts. By hand: tools/check cpp. A wheel holds only the guard, and the page built before: tools/wheels.
cmake_minimum_required(VERSION 3.22)
project(rospider-os LANGUAGES CXX)

option(ROSPIDER_WHEEL "Only the guard, for the Python package" OFF)
option(ROSPIDER_SANITIZE "Address and undefined behavior sanitizers" OFF)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()

# Every target of ours links this: warnings, sanitizers, contracts/errors.hpp, the release number.
file(STRINGS pyproject.toml version_line REGEX "^version = \"[0-9.]+\"$")
string(REGEX REPLACE ".*\"(.+)\"" "\\1" ROSPIDER_VERSION "${version_line}")
add_library(rospider_common INTERFACE)
target_include_directories(rospider_common INTERFACE ${CMAKE_CURRENT_SOURCE_DIR}/contracts)
target_compile_options(rospider_common INTERFACE -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Werror)
target_compile_definitions(rospider_common INTERFACE ROSPIDER_ROOT="${CMAKE_CURRENT_SOURCE_DIR}"
  ROSPIDER_VERSION="${ROSPIDER_VERSION}")
if(ROSPIDER_SANITIZE)
  add_compile_options(-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer)
  add_link_options(-fsanitize=address,undefined)
endif()

# third_party is not ours: no warnings from there.
add_library(rospider_json INTERFACE)
target_include_directories(rospider_json SYSTEM INTERFACE third_party/json)
add_library(rospider_doctest INTERFACE)
target_include_directories(rospider_doctest SYSTEM INTERFACE third_party/doctest)

if(ROSPIDER_WHEEL)
  if(NOT EXISTS ${CMAKE_CURRENT_SOURCE_DIR}/page/dist/index.html)
    message(FATAL_ERROR "The page is not built, and a wheel without it would be of little use. Run: tools/wheels")
  endif()
  install(DIRECTORY page/dist/ DESTINATION rospider_os/page COMPONENT page)
  add_subdirectory(guard)
  return()
endif()

enable_testing()
add_subdirectory(tests/cpp)
foreach(part guard compute camera)
  if(EXISTS ${CMAKE_CURRENT_SOURCE_DIR}/${part}/CMakeLists.txt)
    add_subdirectory(${part})
  endif()
endforeach()
