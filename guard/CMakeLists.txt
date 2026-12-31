# The guard: the only program that talks to the control board.
add_library(guard_parts STATIC
  core/authority.cpp core/commands.cpp core/core.cpp core/health.cpp core/limiter.cpp core/messages.cpp core/notes.cpp
  core/own_body.cpp core/player.cpp core/robot.cpp core/state.cpp core/way_down.cpp
  drivers/rospider_board/board.cpp drivers/rospider_board/packets.cpp
  program/door.cpp program/program.cpp)
target_include_directories(guard_parts PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(guard_parts PUBLIC rospider_common rospider_json)

add_executable(rospider-guard program/main.cpp)
target_link_libraries(rospider-guard PRIVATE guard_parts)
install(TARGETS rospider-guard DESTINATION rospider_os/bin COMPONENT guard)

if(NOT ROSPIDER_WHEEL)
  add_subdirectory(tests)
endif()
