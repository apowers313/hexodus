add_executable(guard_test main.cpp memory.cpp world.cpp parts_test.cpp messages_test.cpp states_test.cpp rules_test.cpp
  chimes_test.cpp control_test.cpp motion_test.cpp both_sides_test.cpp own_body_test.cpp posture_test.cpp board_test.cpp touch_test.cpp cost_test.cpp doors_test.cpp fuzz_test.cpp)
target_link_libraries(guard_test PRIVATE guard_parts hexodus_doctest util)
add_test(NAME guard COMMAND guard_test)
