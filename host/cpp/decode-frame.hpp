// SPDX-License-Identifier: LGPL-3.0-or-later
#pragma once

#include <bit>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <stdexcept>
#include <vector>

namespace capability_frame {
constexpr size_t header_size = 48;
constexpr size_t descriptor_size = 24;
constexpr size_t frame_limit = 8176;
constexpr uint64_t window_ticks = 4480;

inline uint64_t field(std::span<const uint8_t> bytes, size_t offset, size_t size)
{
    if (offset > bytes.size() || size > bytes.size() - offset)
        throw std::invalid_argument("Truncated frame field");
    uint64_t value = 0;
    for (size_t i = 0; i < size; ++i)
        value |= uint64_t(bytes[offset + i]) << (8 * i);
    return value;
}

struct Lane {
    unsigned id;
    uint32_t sequence, epoch, dropped;
    uint64_t first;
    size_t offset, samples;
    unsigned flags;
};

struct Packet {
    uint32_t sequence, cohort, present;
    uint64_t tick;
    unsigned part, parts;
    std::vector<Lane> lanes;
};

inline Packet decode(std::span<const uint8_t> bytes)
{
    if (bytes.size() < header_size || bytes.size() > frame_limit || bytes.size() % 8)
        throw std::invalid_argument("Invalid frame size");

    Packet result{
        uint32_t(field(bytes, 16, 4)), uint32_t(field(bytes, 32, 4)),
        uint32_t(field(bytes, 36, 4)), field(bytes, 24, 8),
        unsigned(field(bytes, 40, 2)), unsigned(field(bytes, 42, 2)), {}};
    const auto word = 0x20000000u | ((result.sequence & 4095) << 16) | bytes.size();
    if (field(bytes, 0, 4) != word || field(bytes, 4, 4) != 0xc0
        || field(bytes, 20, 4) != 0x584d3243u || field(bytes, 44, 4) != 1
        || !result.present || (result.present & ~result.cohort)
        || result.part >= result.parts || result.parts > unsigned(std::popcount(result.cohort)))
        throw std::invalid_argument("Invalid mixed-rate header");

    size_t descriptor = header_size;
    const auto lane_count = std::popcount(result.present);
    result.lanes.reserve(lane_count);
    size_t cursor = descriptor + descriptor_size * lane_count;
    uint64_t first = std::numeric_limits<uint64_t>::max();
    for (unsigned lane = 0; lane < 32; ++lane) {
        if (!(result.present & (uint32_t(1) << lane)))
            continue;
        const Lane block{lane, uint32_t(field(bytes, descriptor, 4)),
            uint32_t(field(bytes, descriptor + 4, 4)), uint32_t(field(bytes, descriptor + 16, 4)),
            field(bytes, descriptor + 8, 8), cursor, size_t(field(bytes, descriptor + 20, 2)),
            unsigned(field(bytes, descriptor + 23, 1))};
        if (field(bytes, descriptor + 22, 1) != lane || !block.samples
            || block.first < result.tick || block.first - result.tick >= window_ticks
            || cursor > bytes.size() || block.samples > (bytes.size() - cursor) / 4)
            throw std::invalid_argument("Invalid mixed-rate lane descriptor");
        if (block.first < first)
            first = block.first;
        result.lanes.push_back(block);
        descriptor += descriptor_size;
        cursor += 4 * block.samples;
    }
    const auto expected_first = (field(bytes, 8, 4) << 32) | field(bytes, 12, 4);
    if (first != expected_first || bytes.size() - cursor != (8 - cursor % 8) % 8
        || field(bytes, cursor, bytes.size() - cursor))
        throw std::invalid_argument("Invalid timestamp or padding");
    return result;
}

}
