cmake_minimum_required(VERSION 3.18)

project(delivery_scale_optimaru VERSION 1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

include(OptimaruEngine)
optimaru_use_case(optimaru_vehicle_routing vehicle_routing vrp)

add_executable(delivery_scale_optimaru main.cpp)
target_link_libraries(delivery_scale_optimaru PRIVATE optimaru_vehicle_routing)
