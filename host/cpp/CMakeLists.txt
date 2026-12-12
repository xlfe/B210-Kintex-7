cmake_minimum_required(VERSION 3.20)
project(b210_swaar_host CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(PkgConfig REQUIRED)
pkg_check_modules(UHD REQUIRED IMPORTED_TARGET uhd)
find_package(Boost REQUIRED)

add_compile_options(-Wall -Wextra)

# Offline decoder for one capability frame per file. No UHD needed.
add_executable(b210-capability-decode decode.cpp)

# Read the FPGA's factory-unique DNA through UHD.
add_executable(b210-read-dna read-board-dna.cpp)
target_link_libraries(b210-read-dna PRIVATE PkgConfig::UHD Boost::headers)

# Reference receiver used for release qualification: spectrum, lanes,
# retune checks and continuity audit. Needs the patched UHD at run time.
add_executable(b210-capability-rx capability-exercise.cpp)
target_link_libraries(b210-capability-rx PRIVATE PkgConfig::UHD Boost::headers)

install(TARGETS b210-capability-decode b210-read-dna b210-capability-rx)
