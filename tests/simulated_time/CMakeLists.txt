# Simulated time for the tests: README.md in this folder. Never part of a release.
add_library(simulated_time SHARED library.cpp)
target_link_libraries(simulated_time PRIVATE hexodus_common ${CMAKE_DL_LIBS})
target_compile_options(simulated_time PRIVATE -ftls-model=initial-exec)  # a signal handler looks at it
add_library(ends_between MODULE ends_between.cpp)  # for a test of the conductor
target_link_libraries(ends_between PRIVATE hexodus_common ${CMAKE_DL_LIBS})
add_executable(simulated-time conductor.cpp)
target_link_libraries(simulated-time PRIVATE hexodus_common)
