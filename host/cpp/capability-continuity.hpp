// SPDX-License-Identifier: LGPL-3.0-or-later
#pragma once

#include "decode-frame.hpp"

#include <array>
#include <optional>
#include <ostream>

namespace capability_live {

// This monitor covers the fixed, steady board proof profile. Retunes
// and other packet shapes still use the offline proof audit.
class Continuity {
public:
    explicit Continuity(std::array<uint32_t, 8> epochs, bool pattern = false)
        : pattern(pattern), epochs(epochs) {}

    void push(std::span<const uint8_t> frame)
    {
        ++packets;
        octets += frame.size();
        try {
            if (capability_frame::field(frame, 16, 4) == 0x42443243
                && capability_frame::field(frame, 20, 4) != 0x584d3243) {
                spectrum(frame);
            } else {
                lanes(frame);
            }
        } catch (const std::invalid_argument&) {
            ++invalid_frames;
        }
    }

    std::array<uint64_t, 2> iq_counts() const { return {iq_checked, iq_mismatches}; }

    void write(std::ostream& out) const
    {
        bool clean = invalid_frames == 0 && lane_windows != 0
            && lane_windows_missing == 0 && aggregate_sequence.gaps == 0;
        out << "{\"packets\":" << packets << ",\"chdr_bytes\":" << octets
            << ",\"invalid_frames\":" << invalid_frames
            << ",\"lane_windows\":" << lane_windows
            << ",\"lane_windows_missing\":" << lane_windows_missing
            << ",\"aggregate_sequence_gaps\":" << aggregate_sequence.gaps
            << ",\"largest_lane_window_gap\":{\"windows\":" << largest_gap
            << ",\"first_missing_tick\":" << gap_start
            << ",\"next_observed_tick\":" << gap_end << "},\"lanes\":[";
        for (size_t i = 0; i < lane_rows.size(); ++i) {
            const auto& row = lane_rows[i];
            clean &= row.previous.has_value() && row.sequence_gaps == 0 && row.drop_advances == 0
                && row.aperture_gaps == 0 && row.absent == 0;
            out << (i ? "," : "") << "{\"samples\":" << row.samples
                << ",\"sequence_gaps\":" << row.sequence_gaps
                << ",\"drop_advances\":" << row.drop_advances
                << ",\"aperture_gaps\":" << row.aperture_gaps
                << ",\"absent_windows\":" << row.absent << '}';
        }
        out << "],\"spectra\":[";
        for (size_t i = 0; i < spectrum_rows.size(); ++i) {
            const auto& row = spectrum_rows[i];
            clean &= row.complete >= 2 && row.incomplete == 0 && row.sequence.gaps == 0
                && row.drop_advances == 0;
            out << (i ? "," : "") << "{\"complete\":" << row.complete
                << ",\"incomplete\":" << row.incomplete
                << ",\"sequence_gaps\":" << row.sequence.gaps
                << ",\"drop_advances\":" << row.drop_advances
                << ",\"trailing_partial\":" << (row.pending ? "true" : "false") << '}';
        }
        clean &= !pattern || (iq_checked != 0 && iq_mismatches == 0);
        out << "],\"iq_pattern_enabled\":" << (pattern ? "true" : "false")
            << ",\"iq_checked\":" << iq_checked << ",\"iq_mismatches\":" << iq_mismatches;
        out << ",\"continuity_passed\":" << (clean ? "true" : "false") << "}\n";
    }

private:
    bool pattern;
    uint64_t iq_checked{}, iq_mismatches{};
    static void check(bool condition)
    {
        if (!condition)
            throw std::invalid_argument("Invalid steady capability frame");
    }

    struct Sequence {
        std::optional<uint32_t> previous;
        uint64_t gaps{};
        void push(uint32_t current)
        {
            if (previous) {
                const uint32_t delta = current - *previous;
                check(delta != 0 && delta < (uint32_t{1} << 31));
                gaps += delta - 1;
            }
            previous = current;
        }
    };

    struct LaneRow {
        std::optional<capability_frame::Lane> previous;
        uint64_t samples{}, sequence_gaps{}, drop_advances{}, aperture_gaps{}, absent{};
    };

    struct SpectrumRow {
        Sequence sequence;
        std::optional<std::array<uint64_t, 7>> pending;
        std::optional<uint64_t> last_tick;
        std::optional<uint32_t> dropped;
        uint64_t complete{}, incomplete{}, drop_advances{};
    };

    void lanes(std::span<const uint8_t> frame)
    {
        const auto packet = capability_frame::decode(frame);
        check(packet.part == 0 && packet.parts == 1 && packet.cohort == 255);
        for (const auto& lane : packet.lanes)
            check(lane.id < epochs.size() && lane.epoch == epochs[lane.id]);
        constexpr auto period = capability_frame::window_ticks;
        if (last_window)
            check(packet.tick > *last_window && (packet.tick - *last_window) % period == 0);
        aggregate_sequence.push(packet.sequence);
        if (last_window) {
            const auto missing = (packet.tick - *last_window) / period - 1;
            lane_windows_missing += missing;
            if (missing > largest_gap) {
                largest_gap = missing;
                gap_start = *last_window + period;
                gap_end = packet.tick;
            }
        }
        last_window = packet.tick;
        ++lane_windows;
        for (size_t i = 0; i < lane_rows.size(); ++i)
            lane_rows[i].absent += (packet.present & (1u << i)) == 0;
        constexpr std::array<uint64_t, 8> tick_steps{28, 224, 1120, 1120, 28, 224, 1120, 1120};
        for (const auto& lane : packet.lanes) {
            auto& row = lane_rows[lane.id];
            if (row.previous) {
                const auto& previous = *row.previous;
                const uint32_t delta = lane.sequence - previous.sequence;
                row.sequence_gaps += delta != previous.samples;
                row.drop_advances += lane.dropped != previous.dropped;
                row.aperture_gaps += delta == 0 || delta >= (uint32_t{1} << 31)
                    || lane.first <= previous.first || lane.first - previous.first != delta * tick_steps[lane.id];
            }
            if (pattern) {
                for (size_t sample = 0; sample < lane.samples; ++sample) {
                    const uint32_t sequence = lane.sequence + uint32_t(sample);
                    const uint32_t expected = 0xa56c3db2u ^ sequence ^ (sequence << 11)
                        ^ (sequence << 23) ^ (uint32_t(lane.id) << 28);
                    iq_mismatches += capability_frame::field(frame, lane.offset + 4 * sample, 4)
                        != expected;
                }
                iq_checked += lane.samples;
            }
            row.samples += lane.samples;
            row.previous = lane;
        }
    }

    void spectrum(std::span<const uint8_t> frame)
    {
        using capability_frame::field;
        const auto packet = uint32_t(field(frame, 20, 4));
        const auto header = 0x20000000u | ((packet & 4095u) << 16) | frame.size();
        const auto flags = field(frame, 58, 2);
        const auto channel = field(frame, 60, 1);
        check(field(frame, 0, 4) == header && field(frame, 4, 4) == 0xc0 && channel < 2
            && (flags & ~8u) == 3 && field(frame, 56, 2) == 16
            && field(frame, 61, 3) == 0x010003 && field(frame, 32, 4) == 2'240'000);
        const auto first = field(frame, 52, 2);
        const auto count = field(frame, 54, 2);
        constexpr unsigned bins_per_first_packet = (capability_frame::frame_limit - 64) / 2;
        check((first == 0 && count == bins_per_first_packet)
            || (first == bins_per_first_packet && count == 4096 - bins_per_first_packet));
        const auto end = 64 + 2 * count;
        check(frame.size() == ((end + 7) & ~uint64_t{7}) && field(frame, end, frame.size() - end) == 0);
        const auto tick = (field(frame, 8, 4) << 32) | field(frame, 12, 4);
        const auto dropped = uint32_t(field(frame, 40, 4));
        const std::array meta{tick, field(frame, 24, 8), field(frame, 32, 8), field(frame, 40, 8),
            field(frame, 44, 8), flags, field(frame, 56, 2)};
        auto& row = spectrum_rows[channel];
        row.sequence.push(packet);
        row.drop_advances += row.dropped && dropped != *row.dropped;
        row.dropped = dropped;
        if (first == 0) {
            row.incomplete += row.pending.has_value();
            row.pending = meta;
        } else if (row.pending) {
            const bool matched = *row.pending == meta && (!row.last_tick || tick > *row.last_tick);
            row.complete += matched;
            row.incomplete += !matched;
            if (matched)
                row.last_tick = tick;
            row.pending.reset();
        }
    }

    const std::array<uint32_t, 8> epochs;
    std::optional<uint64_t> last_window;
    Sequence aggregate_sequence;
    uint64_t packets{}, octets{}, invalid_frames{}, lane_windows{}, lane_windows_missing{};
    uint64_t largest_gap{}, gap_start{}, gap_end{};
    std::array<LaneRow, 8> lane_rows{};
    std::array<SpectrumRow, 2> spectrum_rows{};
};
}
