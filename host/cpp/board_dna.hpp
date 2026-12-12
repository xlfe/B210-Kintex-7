// SPDX-License-Identifier: LGPL-3.0-or-later
#pragma once

#include <uhd/usrp/multi_usrp.hpp>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>

namespace board_identity {
constexpr uint64_t dna_mask = (uint64_t{1} << 57) - 1;
constexpr uint32_t readback_offset = 254 * 8;

inline uint64_t read(const uhd::usrp::multi_usrp::sptr& radio)
{
    const auto first = radio->get_user_settings_iface(0);
    const auto second = radio->get_user_settings_iface(1);
    if (!first || !second)
        throw std::runtime_error("Board DNA settings interface unavailable");
    const auto word = first->peek64(readback_offset);
    if ((word >> 57) != 0x56 || !(word & dna_mask)
        || word != second->peek64(readback_offset))
        throw std::runtime_error("Board DNA unavailable or inconsistent across radios");
    return word & dna_mask;
}

inline uint64_t parse(const std::string& value)
{
    if (value.size() != 15 || value.find_first_not_of("0123456789abcdef") != std::string::npos)
        throw std::invalid_argument("Expected DNA as 15 lowercase hexadecimal digits");
    const auto dna = std::stoull(value, nullptr, 16);
    if (dna == 0 || dna > dna_mask)
        throw std::invalid_argument("Expected a nonzero 57-bit DNA");
    return dna;
}

inline void record(const std::string& board, uint64_t dna)
{
    if (board != "board1" && board != "board2")
        throw std::invalid_argument("Expected board1 or board2");
    std::cout << "{\"board\":\"" << board << "\",\"dna\":\"" << std::hex
              << std::setw(15) << std::setfill('0') << dna
              << "\"}" << std::dec << std::setfill(' ') << std::endl;
}

inline void require(const uhd::usrp::multi_usrp::sptr& radio,
    const std::string& board, uint64_t expected)
{
    const auto actual = read(radio);
    if (actual != expected) {
        std::cerr << "FPGA DNA mismatch for " << board << ": observed " << std::hex
                  << actual << ", expected " << expected << std::dec << '\n';
        throw std::runtime_error("Attached FPGA DNA differs from expected board DNA");
    }
    record(board, actual);
}
}
