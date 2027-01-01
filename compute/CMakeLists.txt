# libhexodus_compute.so holds the version for the processor and never needs CUDA. The CUDA part is built apart, with
# the compiler that its CUDA version accepts: compute/cuda/build.
add_library(hexodus_compute SHARED compute.cpp)
target_include_directories(hexodus_compute INTERFACE ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(hexodus_compute PRIVATE hexodus_common ${CMAKE_DL_LIBS})
# The CUDA part is looked for beside this library.
set_target_properties(hexodus_compute PROPERTIES BUILD_RPATH "$ORIGIN" INSTALL_RPATH "$ORIGIN")
install(TARGETS hexodus_compute LIBRARY DESTINATION lib COMPONENT compute)

# Compares both versions with the stored results; installed, because the CUDA part can only be tried on the robot.
add_executable(hexodus-compute-check check.cpp)
target_link_libraries(hexodus-compute-check PRIVATE hexodus_common hexodus_compute)
set_target_properties(hexodus-compute-check PROPERTIES INSTALL_RPATH "$ORIGIN/../lib")
install(TARGETS hexodus-compute-check RUNTIME DESTINATION bin COMPONENT compute)
install(DIRECTORY pictures/ DESTINATION share/rospider/compute COMPONENT compute FILES_MATCHING PATTERN "*.pgm" PATTERN "*.txt")
add_test(NAME compute_stored_results COMMAND hexodus-compute-check ${CMAKE_CURRENT_SOURCE_DIR}/pictures)

# Stand-ins for the CUDA part: one that fails after its first picture, one without a graphics processor, one too old,
# and for tests/camera one that hangs and one that takes its time to open.
foreach(kind fails absent old hangs slow)
  add_library(compute_cuda_${kind} MODULE tests/cuda_stand_in.cpp)
  target_link_libraries(compute_cuda_${kind} PRIVATE hexodus_common)
  target_compile_definitions(compute_cuda_${kind} PRIVATE STAND_IN_${kind})
  set_target_properties(compute_cuda_${kind} PROPERTIES OUTPUT_NAME rospider_compute_cuda
    LIBRARY_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/cuda-${kind})
endforeach()

add_executable(compute_test tests/compute_test.cpp)
target_link_libraries(compute_test PRIVATE hexodus_common hexodus_compute hexodus_doctest)
add_test(NAME compute COMMAND compute_test --test-suite=processor)
foreach(kind fails absent old)
  add_test(NAME compute_cuda_${kind} COMMAND compute_test --test-suite=cuda-${kind})
  set_tests_properties(compute_cuda_${kind} PROPERTIES
    ENVIRONMENT "LD_LIBRARY_PATH=${CMAKE_CURRENT_BINARY_DIR}/cuda-${kind}")
endforeach()
