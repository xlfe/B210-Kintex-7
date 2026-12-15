// Offline native decoder for one mixed-rate CHDR frame per input file.
#include "decode-frame.hpp"

#include <bit>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <span>
#include <stdexcept>
#include <vector>

namespace {
using capability_frame::decode;
using capability_frame::field;
using capability_frame::frame_limit;
using capability_frame::Packet;

void print(const Packet& packet, std::span<const uint8_t> bytes)
{
    std::cout << "{\"sequence\":" << packet.sequence << ",\"window_tick\":" << packet.tick
              << ",\"cohort\":" << packet.cohort << ",\"present\":" << packet.present
              << ",\"part\":" << packet.part << ",\"parts\":" << packet.parts << ",\"lanes\":[";
    for (size_t i = 0; i < packet.lanes.size(); ++i) {
        const auto& lane = packet.lanes[i];
        if (i) std::cout << ',';
        std::cout << "{\"lane\":" << lane.id << ",\"sequence\":" << lane.sequence
                  << ",\"epoch\":" << lane.epoch << ",\"tick\":" << lane.first
                  << ",\"dropped\":" << lane.dropped << ",\"flags\":" << lane.flags
                  << ",\"iq\":[";
        for (size_t j = 0; j < lane.samples; ++j) {
            if (j) std::cout << ',';
            const auto word = uint32_t(field(bytes, lane.offset + 4 * j, 4));
            const auto i_code = uint16_t(word >> 16);
            const auto q_code = uint16_t(word);
            std::cout << std::bit_cast<int16_t>(i_code) << ','
                      << std::bit_cast<int16_t>(q_code);
        }
        std::cout << "]}";
    }
    std::cout << "]}\n";
}
}

int main(int argc, char** argv)
{
    if (argc != 2) {
        std::cerr << "Usage: decode FRAME\n";
        return 2;
    }
    try {
        std::ifstream input(argv[1], std::ios::binary);
        std::vector<uint8_t> bytes(frame_limit + 1);
        input.read(reinterpret_cast<char*>(bytes.data()), bytes.size());
        if (input.bad() || !input.eof())
            throw std::invalid_argument("Unreadable frame or frame exceeds limit");
        bytes.resize(input.gcount());
        print(decode(bytes), bytes);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
