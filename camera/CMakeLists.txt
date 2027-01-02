# hexodus-camera. Both libraries are linked into the program, so that the camera maker's library, which brings copies
# of its own, never meets them. The adapter for that library is compiled on the robot: sources/aurora930/README.md.
set(jpeg_hint ${PROJECT_SOURCE_DIR}/.tools/turbojpeg)
find_path(TURBOJPEG_INCLUDE turbojpeg.h HINTS ${jpeg_hint}/include)
find_library(TURBOJPEG_LIBRARY NAMES libturbojpeg.a turbojpeg HINTS ${jpeg_hint}/lib64)
if(NOT TURBOJPEG_INCLUDE OR NOT TURBOJPEG_LIBRARY)
  message(FATAL_ERROR "The camera program needs libturbojpeg. Run tools/setup, or install libturbojpeg0-dev")
endif()
find_path(ZLIB_INCLUDE zlib.h)
find_library(ZLIB_LIBRARY NAMES libz.a z)
if(NOT ZLIB_INCLUDE OR NOT ZLIB_LIBRARY)
  message(FATAL_ERROR "The camera program needs zlib. Install zlib1g-dev")
endif()
find_package(Threads REQUIRED)

add_library(hexodus_camera STATIC capture.cpp picture.cpp render.cpp request.cpp server.cpp watch.cpp
  sources/aurora930/aurora930.cpp sources/recorded/recorded.cpp sources/simulated/simulated.cpp)
target_include_directories(hexodus_camera PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_include_directories(hexodus_camera SYSTEM PRIVATE ${TURBOJPEG_INCLUDE} ${ZLIB_INCLUDE})
target_link_libraries(hexodus_camera PUBLIC hexodus_common hexodus_json hexodus_compute Threads::Threads
  PRIVATE ${TURBOJPEG_LIBRARY} ${ZLIB_LIBRARY} ${CMAKE_DL_LIBS})

add_executable(hexodus-camera main.cpp)
target_link_libraries(hexodus-camera PRIVATE hexodus_camera)
set_target_properties(hexodus-camera PROPERTIES INSTALL_RPATH "$ORIGIN/../lib")
install(TARGETS hexodus-camera RUNTIME DESTINATION bin COMPONENT camera)

# hexodus-video: a program of its own, started by the recorder for each video.
set(vpx_hint ${PROJECT_SOURCE_DIR}/.tools/vpx)
find_path(VPX_INCLUDE vpx/vp8cx.h HINTS ${vpx_hint}/include)
find_library(VPX_LIBRARY NAMES libvpx.a vpx HINTS ${vpx_hint}/lib)
if(NOT VPX_INCLUDE OR NOT VPX_LIBRARY)
  message(FATAL_ERROR "The video program needs libvpx. Run tools/setup, or install libvpx-dev")
endif()
add_executable(hexodus-video video.cpp picture.cpp)
target_include_directories(hexodus-video SYSTEM PRIVATE ${VPX_INCLUDE} ${TURBOJPEG_INCLUDE} ${ZLIB_INCLUDE})
target_link_libraries(hexodus-video PRIVATE hexodus_common ${VPX_LIBRARY} ${TURBOJPEG_LIBRARY} ${ZLIB_LIBRARY}
  Threads::Threads m)
install(TARGETS hexodus-video RUNTIME DESTINATION bin COMPONENT camera)

# Takes the place of the adapter that is compiled on the robot.
add_library(camera_adapter_stand_in MODULE tests/adapter_stand_in.cpp)
target_link_libraries(camera_adapter_stand_in PRIVATE hexodus_common)
set_target_properties(camera_adapter_stand_in PROPERTIES OUTPUT_NAME hexodus_camera_aurora930
  LIBRARY_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/adapter)
# One that was compiled before there were facts of the library, and before the rename.
add_library(camera_adapter_before_facts MODULE tests/adapter_stand_in.cpp)
target_link_libraries(camera_adapter_before_facts PRIVATE hexodus_common)
target_compile_definitions(camera_adapter_before_facts PRIVATE BEFORE_FACTS
  hexodus_camera_adapter_v1=rospider_camera_adapter_v1)
set_target_properties(camera_adapter_before_facts PROPERTIES OUTPUT_NAME hexodus_camera_aurora930
  LIBRARY_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/adapter-before-facts)

# Takes the place of the compute library.
add_library(camera_compute_stand_in SHARED tests/compute_stand_in.cpp)
target_include_directories(camera_compute_stand_in PRIVATE ${PROJECT_SOURCE_DIR}/compute)
target_link_libraries(camera_compute_stand_in PRIVATE hexodus_common)
set_target_properties(camera_compute_stand_in PROPERTIES OUTPUT_NAME hexodus_compute
  LIBRARY_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/compute-fails-once)

add_executable(camera_test tests/camera_test.cpp)
target_link_libraries(camera_test PRIVATE hexodus_camera hexodus_doctest)
target_compile_definitions(camera_test PRIVATE CAMERA_ADAPTER_STAND_IN="${CMAKE_CURRENT_BINARY_DIR}/adapter")
add_dependencies(camera_test camera_adapter_stand_in camera_adapter_before_facts)
add_test(NAME camera COMMAND camera_test)

# The program itself, asked over its socket by the Python side. "tools/check python" does that with the usual build.
find_program(PYTEST pytest HINTS ${PROJECT_SOURCE_DIR}/.venv/bin)
if(PYTEST AND HEXODUS_SANITIZE)
  add_test(NAME camera_program COMMAND ${PYTEST} -m "not slow" tests/camera WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
  # In real time: a sanitizer must be the first library itself, and it halts the whole program to look for leaks.
  set_tests_properties(camera_program PROPERTIES ENVIRONMENT
    "HEXODUS_CAMERA=$<TARGET_FILE:hexodus-camera>;SIMULATED_TIME=no")
endif()
