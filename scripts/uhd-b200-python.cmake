# UHD 4.11 includes RFNoC internal headers from pyuhd even when MPMD is off.
# Apply the missing include directory after UHD defines the Python target.
function(uhd_b200_configure)
    if(TARGET pyuhd AND NOT ENABLE_MPMD)
        target_include_directories(pyuhd PRIVATE "${CMAKE_SOURCE_DIR}/lib/include")
    endif()
    if(B210_C0_DEMUX_TEST)
        add_executable(b210_c0_demux_test
            "${B210_C0_DEMUX_TEST}"
            "${CMAKE_SOURCE_DIR}/tests/common/mock_zero_copy.cpp")
        target_include_directories(b210_c0_demux_test PRIVATE
            "${CMAKE_SOURCE_DIR}/lib/include"
            "${CMAKE_SOURCE_DIR}/tests/common")
        target_link_libraries(b210_c0_demux_test PRIVATE uhd Boost::headers)
        # Keep the executable's assertions active in the Release build.
        target_compile_options(b210_c0_demux_test PRIVATE -UNDEBUG)
        add_test(NAME b210_c0_demux_test COMMAND b210_c0_demux_test)
    endif()
endfunction()
cmake_language(DEFER CALL uhd_b200_configure)
