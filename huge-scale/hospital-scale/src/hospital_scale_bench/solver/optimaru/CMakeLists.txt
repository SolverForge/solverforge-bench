cmake_minimum_required(VERSION 3.18)

project(hospital_scale_optimaru VERSION 1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

include(OptimaruEngine)
optimaru_use_case(optimaru_employee_scheduling employee_scheduling es)

add_executable(hospital_scale_optimaru main.cpp)
target_link_libraries(hospital_scale_optimaru PRIVATE optimaru_employee_scheduling)
