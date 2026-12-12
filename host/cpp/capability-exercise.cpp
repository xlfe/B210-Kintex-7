// SPDX-License-Identifier: LGPL-3.0-or-later
#include "board_dna.hpp"
#include "capability-continuity.hpp"

#include <uhd/property_tree.hpp>
#include <uhd/types/metadata.hpp>
#include <uhd/types/stream_cmd.hpp>
#include <uhd/types/wb_iface.hpp>

#include <algorithm>
#include <array>
#include <chrono>
#include <complex>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <optional>
#include <stdexcept>
#include <string>
#include <sys/resource.h>
#include <thread>
#include <vector>

namespace {
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
constexpr uint64_t radio_rate = 56'000'000;
constexpr uint64_t stock_rate = 1'000'000;
constexpr uint32_t c0_signature = 0x43300000;
constexpr std::array<unsigned, 8> rate_indices{0, 3, 6, 6, 0, 3, 6, 6};
constexpr std::array<unsigned, 8> rates{2'000'000, 1'000'000, 500'000, 250'000,
                                       200'000, 100'000, 50'000, 25'000};
constexpr uint32_t lane_signature = 0x43324c;
constexpr uint32_t spectrum_signature = 0x433244;
constexpr size_t changed_lane = 1;
constexpr uint32_t retune_phase = uint32_t(-7'669'584); // +100 kHz at 56 MS/s
using Regs = uhd::wb_iface::sptr;
using Radio = uhd::usrp::multi_usrp;

void require(bool check, const char* error)
{
    if (!check)
        throw std::runtime_error(error);
}

struct LaneState {
    uint32_t epoch;
    uint32_t phase;
    unsigned rate_index;
    unsigned profile;
    bool operator==(const LaneState&) const = default;
};

uint64_t read_bank(const Regs& regs)
{
    const auto word = regs->peek64(29 * 8);
    require((word >> 40) == lane_signature && ((word >> 33) & 63) == rate_indices.size(),
            "Wrong capability lane bank");
    return word;
}

std::optional<LaneState> read_selected(const Regs& regs, size_t lane)
{
    const auto state = regs->peek64(30 * 8);
    const auto phase = regs->peek64(31 * 8);
    if (state >> 39 != lane || phase >> 32 != lane || regs->peek64(30 * 8) != state)
        return std::nullopt;
    return LaneState{uint32_t(state), uint32_t(phase),
                     unsigned(state >> 32) & 7, unsigned(state >> 35) & 15};
}

void submit_lane(const Regs& regs, size_t lane, LaneState state)
{
    require(!(read_bank(regs) & (uint64_t{1} << lane)), "Previous lane update is pending");
    regs->poke32(63 * 4, 0x80000000);
    regs->poke32(61 * 4, state.phase);
    regs->poke32(62 * 4, state.rate_index | (state.profile << 3));
    regs->poke32(63 * 4, uint32_t(lane));
}

void write_lane(std::ostream& trace, const char* phase, size_t lane, LaneState state)
{
    trace << "{\"stage\":\"" << phase << "\",\"lane\":" << lane
          << ",\"epoch\":" << state.epoch << ",\"phase_word\":" << state.phase
          << ",\"rate_hz\":" << rates.at(state.rate_index)
          << ",\"filter_profile\":" << state.profile << "}\n";
}

uint32_t spectrum_epoch(const Regs& regs)
{
    const auto value = regs->peek64(28 * 8);
    require(value >> 40 == spectrum_signature, "Wrong capability spectrum interface");
    require(!(value & (uint64_t{1} << 33)), "Spectrum command was rejected");
    return uint32_t(value);
}

void configure_spectrum(const Regs& regs)
{
    (void)spectrum_epoch(regs);
    regs->poke32(60 * 4, 4);
    regs->poke32(56 * 4, 3 | (16 << 4) | (1 << 20) | (1 << 21));
    regs->poke32(57 * 4, 2'240'000);
    regs->poke32(58 * 4, 7'102'189);
    regs->poke32(59 * 4, 6'313'057);
    regs->poke32(60 * 4, 1);
    regs->poke32(54 * 4, 1);
}

struct StockStats {
    uint64_t packets = 0, samples = 0, overflow = 0, sequence_errors = 0;
    uint64_t timestamp_missing = 0, gaps = 0, overlaps = 0, lost_samples = 0, timeouts = 0;
    uint64_t other_errors = 0;
    std::optional<int64_t> expected_tick;
    std::optional<Clock::time_point> last_buffer;
    std::optional<int64_t> max_buffer_gap_us;
};

constexpr double stock_recv_timeout_seconds = 0.02;

class Capture {
public:
    Capture(const Radio::sptr& radio, const std::array<Regs, 2>& regs, bool ordinary)
        : tree(radio->get_tree()), regs(regs),
          lease(tree->access<bool>(extension / "lease")),
          status(tree->access<uint64_t>(extension / "status")),
          copy_drops(tree->access<uint64_t>(extension / "host_copy_drops")),
          receive(tree->access<std::vector<uint8_t>>(extension / (ordinary ? "packet" : "packet_idle")))
    {
        (void)state();
        if (ordinary) {
            require((regs[0]->peek64(25 * 8) & 3) == 0, "Wideband DDC bypass is enabled");
            radio->set_rx_rate(stock_rate, 0);
            require(radio->get_rx_rate(0) == stock_rate && radio->get_master_clock_rate() == radio_rate,
                    "Could not select 1 MS/s ordinary RX at fixed 56 MHz");
            uhd::stream_args_t args("sc16", "sc16");
            args.channels = {0};
            stock = radio->get_rx_stream(args);
            buf.resize(stock->get_max_num_samps());
        }
    }

    ~Capture()
    {
        if (closed)
            return;
        for (const auto& iface : regs)
            try { iface->poke32(54 * 4, 0); } catch (...) {}
        try { lease.set(false); } catch (...) {}
        if (stock) {
            try {
                stock->issue_stream_cmd(uhd::stream_cmd_t::STREAM_MODE_STOP_CONTINUOUS);
            } catch (...) {}
        }
    }

    void start()
    {
        if (stock) {
            uhd::stream_cmd_t command(uhd::stream_cmd_t::STREAM_MODE_START_CONTINUOUS);
            command.stream_now = true;
            stock->issue_stream_cmd(command);
        }
        lease.set(true);
        require(state() & (uint64_t{1} << 32), "C0 lease did not activate");
        next_renew = Clock::now() + 100ms;
    }

    void stop()
    {
        for (const auto& iface : regs)
            iface->poke32(54 * 4, 0);
        lease.set(false);
        const auto deadline = Clock::now() + 2s;
        while (state() & (uint64_t{1} << 32)) {
            require(Clock::now() < deadline, "C0 lease did not close");
            std::this_thread::sleep_for(1ms);
        }
        if (stock)
            stock->issue_stream_cmd(uhd::stream_cmd_t::STREAM_MODE_STOP_CONTINUOUS);
        closed = true;
    }

    uint64_t state() const
    {
        const auto word = status.get();
        require((uint32_t(word >> 32) & 0xfffffffc) == c0_signature, "Wrong C0 status signature");
        return word;
    }

    void measure(std::ostream* out)
    {
        data = out;
        measuring = true;
        c0_start = uint32_t(state());
        copy_start = copy_drops.get();
    }

    void next_window(std::ostream* out)
    {
        c0_packets = c0_bytes = 0;
        const auto expected = stock_stats.expected_tick;
        const auto last_buffer = stock_stats.last_buffer;
        stock_stats = {};
        stock_stats.expected_tick = expected;
        stock_stats.last_buffer = last_buffer;
        data = out;
        measuring = true;
    }

    void monitor_continuity(capability_live::Continuity& monitor)
    {
        continuity = &monitor;
    }

    void record_stock_events(std::ostream& out)
    {
        stock_events = &out;
        stock_event_start = Clock::now();
    }

    void pump()
    {
        if (Clock::now() >= next_renew) {
            require(state() & (uint64_t{1} << 32), "C0 lease expired during the run");
            lease.set(true);
            next_renew = Clock::now() + 100ms;
        }

        if (stock)
            pump_stock();
        bool any = false;
        for (unsigned i = 0; i < 128; ++i) {
            const auto frame = receive.get();
            if (frame.empty())
                break;
            any = true;
            if (measuring) {
                ++c0_packets;
                c0_bytes += frame.size();
                if (continuity)
                    continuity->push(frame);
            }
            if (data) {
                data->write(reinterpret_cast<const char*>(frame.data()), frame.size());
                require(bool(*data), "C0 capture write failed");
            }
        }
        if (!any && !stock)
            std::this_thread::sleep_for(30us);
    }

    void wait_for(Clock::duration duration)
    {
        const auto finish = Clock::now() + duration;
        while (Clock::now() < finish)
            pump();
    }

    template<typename Predicate>
    void until(Predicate condition)
    {
        const auto deadline = Clock::now() + 2s;
        while (!condition()) {
            require(Clock::now() < deadline, "Capability control did not settle");
            pump();
        }
    }

    LaneState selected(size_t lane)
    {
        regs[0]->poke32(64 * 4, uint32_t(lane));
        std::optional<LaneState> read;
        until([&] {
            read = read_selected(regs[0], lane);
            return read.has_value();
        });
        return *read;
    }

    void await_lane(size_t lane, LaneState expected)
    {
        regs[0]->poke32(64 * 4, uint32_t(lane));
        until([&] {
            const auto bank = read_bank(regs[0]);
            require(!(bank & (uint64_t{1} << 32)), "FPGA rejected the lane update");
            return !(bank & (uint64_t{1} << lane)) && read_selected(regs[0], lane) == expected;
        });
    }

    void report(std::ostream& out, double elapsed, double user_cpu, double system_cpu)
    {
        measuring = false;
        data = nullptr;
        const auto c0_end = uint32_t(state());
        const auto copy_end = copy_drops.get();
        const auto fpga_drops = c0_end - c0_start;
        const auto host_drops = copy_end - copy_start;
        c0_start = c0_end;
        copy_start = copy_end;
        const auto ended = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        out << "{\"window_end_unix_ms\":" << ended
            << ",\"ordinary_requested_rate_hz\":" << (stock ? stock_rate : 0)
            << ",\"elapsed_seconds\":" << elapsed
            << ",\"process_user_cpu_seconds\":" << user_cpu
            << ",\"process_system_cpu_seconds\":" << system_cpu
            << ",\"process_cpu_percent_of_one_core\":" << (user_cpu + system_cpu) * 100 / elapsed
            << ",\"c0_packets\":" << c0_packets << ",\"c0_chdr_bytes\":" << c0_bytes
            << ",\"c0_packets_per_second\":" << c0_packets / elapsed
            << ",\"c0_chdr_mb_per_second\":" << c0_bytes / elapsed / 1e6
            << ",\"c0_fpga_drop_delta\":" << fpga_drops << ",\"c0_host_copy_drops\":" << host_drops
            << ",\"ordinary_packets\":" << stock_stats.packets
            << ",\"ordinary_samples\":" << stock_stats.samples
            << ",\"ordinary_packets_per_second\":" << stock_stats.packets / elapsed
            << ",\"ordinary_sc16_payload_mb_per_second\":" << stock_stats.samples * 4 / elapsed / 1e6
            << ",\"ordinary_timestamp_gaps\":" << stock_stats.gaps
            << ",\"ordinary_estimated_lost_samples\":" << stock_stats.lost_samples
            << ",\"ordinary_timestamp_overlaps\":" << stock_stats.overlaps
            << ",\"ordinary_missing_timestamps\":" << stock_stats.timestamp_missing
            << ",\"ordinary_overflows\":" << stock_stats.overflow
            << ",\"ordinary_sequence_errors\":" << stock_stats.sequence_errors
            << ",\"ordinary_timeouts\":" << stock_stats.timeouts
            << ",\"ordinary_recv_timeout_ms\":";
        if (stock)
            out << stock_recv_timeout_seconds * 1000;
        else
            out << "null";
        out << ",\"ordinary_max_buffer_gap_us\":";
        if (stock_stats.max_buffer_gap_us)
            out << *stock_stats.max_buffer_gap_us;
        else
            out << "null";
        out
            << ",\"ordinary_other_errors\":" << stock_stats.other_errors << "}\n";
    }

private:
    void pump_stock()
    {
        uhd::rx_metadata_t md;
        const auto count = stock->recv(buf.data(), buf.size(), md, stock_recv_timeout_seconds, true);
        if (!measuring)
            return;
        if (md.error_code == uhd::rx_metadata_t::ERROR_CODE_OVERFLOW) {
            if (md.out_of_sequence)
                ++stock_stats.sequence_errors;
            else
                ++stock_stats.overflow;
            if (stock_events) {
                *stock_events << "{\"event\":\""
                    << (md.out_of_sequence ? "sequence_error" : "overflow") << "\""
                    << ",\"host_elapsed_us\":"
                    << std::chrono::duration_cast<std::chrono::microseconds>(
                           Clock::now() - stock_event_start).count();
                if (md.has_time_spec)
                    *stock_events << ",\"device_tick\":" << md.time_spec.to_ticks(radio_rate);
                *stock_events << "}\n";
            }
        } else if (md.error_code == uhd::rx_metadata_t::ERROR_CODE_TIMEOUT) {
            ++stock_stats.timeouts;
        } else if (md.error_code != uhd::rx_metadata_t::ERROR_CODE_NONE) {
            ++stock_stats.other_errors;
        }
        if (!count)
            return;
        const auto returned = Clock::now();
        if (stock_stats.last_buffer) {
            const auto gap = std::chrono::duration_cast<std::chrono::microseconds>(
                returned - *stock_stats.last_buffer).count();
            stock_stats.max_buffer_gap_us = std::max(stock_stats.max_buffer_gap_us.value_or(0), gap);
        }
        stock_stats.last_buffer = returned;
        ++stock_stats.packets;
        stock_stats.samples += count;
        if (!md.has_time_spec) {
            ++stock_stats.timestamp_missing;
            stock_stats.expected_tick.reset();
            return;
        }
        const int64_t tick = md.time_spec.to_ticks(radio_rate);
        if (stock_stats.expected_tick) {
            const int64_t delta = tick - *stock_stats.expected_tick;
            if (delta > 0) {
                ++stock_stats.gaps;
                stock_stats.lost_samples += uint64_t(delta + 55) / 56;
                if (stock_events)
                    *stock_events << "{\"event\":\"gap\",\"start_tick\":" << *stock_stats.expected_tick
                        << ",\"resume_tick\":" << tick << ",\"gap_ticks\":" << delta << "}\n";
            } else if (delta < 0) {
                ++stock_stats.overlaps;
            }
        }
        stock_stats.expected_tick = tick + int64_t(count) * 56;
    }

    const uhd::fs_path extension{"/mboards/0/kintex_c0"};
    uhd::property_tree::sptr tree;
    std::array<Regs, 2> regs;
    uhd::property<bool>& lease;
    uhd::property<uint64_t>& status;
    uhd::property<uint64_t>& copy_drops;
    uhd::property<std::vector<uint8_t>>& receive;
    Clock::time_point next_renew{};
    uhd::rx_streamer::sptr stock;
    std::vector<std::complex<int16_t>> buf;
    capability_live::Continuity* continuity = nullptr;
    std::ostream* data = nullptr;
    bool measuring = false;
    std::ostream* stock_events = nullptr;
    Clock::time_point stock_event_start{};
    bool closed = false;
    StockStats stock_stats;
    uint64_t c0_packets = 0, c0_bytes = 0, copy_start = 0;
    uint32_t c0_start = 0;
};

double seconds(timeval interval)
{
    return static_cast<double>(interval.tv_sec) + 1e-6 * interval.tv_usec;
}

using LaneStates = std::array<LaneState, rate_indices.size()>;

void record_stall_observer(const Radio::sptr& radio, const std::filesystem::path& dir)
{
    const auto tree = radio->get_tree();
    const uhd::fs_path extension{"/mboards/0/kintex_c0"};
    auto& event = tree->access<uint32_t>(extension / "event");
    auto& status = tree->access<uint64_t>(extension / "status");
    std::array<uint64_t, 10> words{};
    try {
        for (size_t word = 0; word < words.size(); ++word) {
            event.set(0x53544100U | uint32_t(word));
            words[word] = status.get();
        }
    } catch (...) {
        try { event.set(0x535441ffU); } catch (...) {}
        throw;
    }
    event.set(0x535441ffU);
    std::ofstream evidence(dir / "stall-observation.json");
    evidence << "{\"clock_hz\":100000000,\"bus_words\":[";
    for (size_t word = 0; word < words.size(); ++word)
        evidence << (word ? "," : "") << words[word];
    evidence << "]}\n";
    evidence.close();
    require(bool(evidence), "Could not record frozen stall observer counters");
}

LaneStates run_arm(const Radio::sptr& radio, const std::array<Regs, 2>& regs, bool ordinary,
    bool observe, std::chrono::seconds stage, const std::filesystem::path& dir,
    const LaneStates* previous = nullptr, int windows = 0, bool counters_only = false,
    bool live_audit = false, std::chrono::microseconds pause = {}, bool pattern = false)
{
    std::cout << "Starting " << dir.filename().string() << std::endl;
    require(radio->get_master_clock_rate() == radio_rate, "Radio clock changed between proof arms");
    std::ofstream capture;
    if (!counters_only)
        capture.open(dir / "c0.bin", std::ios::binary);
    std::ofstream trace(dir / "lane-states.jsonl");
    std::ofstream stats(dir / (windows ? "host-windows.jsonl" : "host-counters.json"));
    require((counters_only || capture) && trace && stats, "Unable to open capability exercise output files");
    Capture session(radio, regs, ordinary);
    session.start();
    std::array<uint32_t, 2> spectrum_expected{};
    for (size_t ch = 0; ch < regs.size(); ++ch) {
        spectrum_expected[ch] = spectrum_epoch(regs[ch]) + 1;
        configure_spectrum(regs[ch]);
    }
    session.until([&] {
        for (size_t ch = 0; ch < regs.size(); ++ch)
            if (spectrum_epoch(regs[ch]) != spectrum_expected[ch])
                return false;
        return true;
    });

    std::array<LaneState, rate_indices.size()> before{};
    for (size_t lane = 0; lane < before.size(); ++lane) {
        before[lane] = session.selected(lane);
        require(before[lane].epoch != 0 && before[lane].rate_index == rate_indices[lane]
                    && before[lane].profile == 0 && before[lane].phase == 0,
                "FPGA did not apply default Mixed N=8 lane settings");
        if (previous)
            require(before[lane] == (*previous)[lane], "Lane state changed between proof arms");
        write_lane(trace, "baseline", lane, before[lane]);
    }
    trace.flush();
    require(bool(trace), "Could not save baseline lane readbacks");
    session.wait_for(500ms);
    if (windows) {
        std::ofstream events(dir / "ordinary-events.jsonl");
        require(bool(events), "Could not open the ordinary RX event log");
        session.record_stock_events(events);
        std::array<uint32_t, 8> epochs{};
        for (size_t lane = 0; lane < epochs.size(); ++lane)
            epochs[lane] = before[lane].epoch;
        capability_live::Continuity monitor(epochs, pattern);
        if (live_audit)
            session.monitor_continuity(monitor);
        std::ofstream pattern_windows;
        if (pattern) {
            pattern_windows.open(dir / "iq-pattern-windows.jsonl");
            require(bool(pattern_windows), "Could not open IQ pattern window evidence");
        }
        auto* sink = counters_only ? nullptr : &capture;
        session.measure(sink);
        for (int index = 1; index <= windows; ++index) {
            const auto iq_before = monitor.iq_counts();
            rusage first{}, last{};
            require(getrusage(RUSAGE_SELF, &first) == 0, "Could not read process CPU counters");
            session.next_window(sink);
            const auto start = Clock::now();
            session.wait_for(stage);
            const auto elapsed = std::chrono::duration<double>(Clock::now() - start).count();
            require(getrusage(RUSAGE_SELF, &last) == 0, "Could not read process CPU counters");
            session.report(stats, elapsed, seconds(last.ru_utime) - seconds(first.ru_utime),
                           seconds(last.ru_stime) - seconds(first.ru_stime));
            if (pattern) {
                const auto iq_after = monitor.iq_counts();
                pattern_windows << "{\"window\":" << index
                    << ",\"checked\":" << iq_after[0] - iq_before[0]
                    << ",\"mismatches\":" << iq_after[1] - iq_before[1] << "}\n";
                pattern_windows.flush();
                require(bool(pattern_windows), "Could not write IQ pattern window evidence");
            }
            stats.flush();
            events.flush();
            require(stats && events, "Could not write capability qualification counters");
            std::cout << "Completed qualification window " << index << " of " << windows << std::endl;
        }
        for (size_t lane = 0; lane < before.size(); ++lane) {
            const auto final = session.selected(lane);
            write_lane(trace, "final", lane, final);
            require(final == before[lane], "Lane settings changed during steady-state qualification");
        }
        session.stop();
        if (!counters_only)
            capture.close();
        trace.close();
        stats.close();
        events.close();
        require((counters_only || capture) && trace && stats && events, "Capability qualification evidence write failed");
        if (live_audit) {
            std::ofstream continuity(dir / "live-continuity.json");
            monitor.write(continuity);
            continuity.close();
            require(bool(continuity), "Could not save live continuity evidence");
        }
        std::ofstream done(dir / "exit.json");
        done << "{\"exit_status\":0}\n";
        done.close();
        require(bool(done), "Could not record qualification completion");
        return before;
    }
    rusage first{}, last{};
    auto send_observer_event = [&](uint32_t event) {
        radio->get_tree()->access<uint32_t>("/mboards/0/kintex_c0/event").set(event);
    };
    if (observe)
        send_observer_event(0x53544180U);
    require(getrusage(RUSAGE_SELF, &first) == 0, "Could not read process CPU counters");
    session.measure(&capture);
    const auto start = Clock::now();
    std::chrono::microseconds measured_pause{};
    if (pause.count()) {
        const auto half = std::chrono::milliseconds(stage) / 2;
        session.wait_for(half);
        const auto pause_start = Clock::now();
        std::this_thread::sleep_for(pause);
        measured_pause = std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - pause_start);
        session.wait_for(std::chrono::milliseconds(stage) - half);
    } else {
        session.wait_for(stage);
    }

    auto target = before[changed_lane];
    ++target.epoch;
    target.phase = retune_phase;
    submit_lane(regs[0], changed_lane, target);
    session.await_lane(changed_lane, target);
    write_lane(trace, "retuned", changed_lane, target);
    session.wait_for(stage);

    ++target.epoch;
    target.rate_index = 4; // 200 kS/s on the 250 kS/s slot
    submit_lane(regs[0], changed_lane, target);
    session.await_lane(changed_lane, target);
    write_lane(trace, "rate_changed", changed_lane, target);
    session.wait_for(stage);

    const auto elapsed = std::chrono::duration<double>(Clock::now() - start).count();
    require(getrusage(RUSAGE_SELF, &last) == 0, "Could not read process CPU counters");
    if (observe)
        send_observer_event(0x53544181U);
    session.report(stats, elapsed, seconds(last.ru_utime) - seconds(first.ru_utime),
                   seconds(last.ru_stime) - seconds(first.ru_stime));
    for (size_t lane = 0; lane < before.size(); ++lane) {
        const auto final = session.selected(lane);
        write_lane(trace, "final", lane, final);
        require(final == (lane == changed_lane ? target : before[lane]),
                "Final state differs from the intended single-lane change");
    }

    auto restored = before[changed_lane];
    restored.epoch = target.epoch + 1;
    submit_lane(regs[0], changed_lane, restored);
    session.await_lane(changed_lane, restored);
    write_lane(trace, "restored", changed_lane, restored);
    session.stop();
    if (observe)
        record_stall_observer(radio, dir);
    if (pause.count()) {
        std::ofstream evidence(dir / "application-pause.json");
        evidence << "{\"requested_us\":" << pause.count()
                 << ",\"measured_us\":" << measured_pause.count() << "}\n";
        evidence.close();
        require(bool(evidence), "Could not record application pause");
    }
    require(radio->get_master_clock_rate() == radio_rate, "Radio clock changed during proof arm");
    before[changed_lane] = restored;
    capture.close();
    trace.close();
    stats.close();
    require(capture && trace && stats, "Capability evidence write failed");
    std::ofstream done(dir / "exit.json");
    done << "{\"exit_status\":0}\n";
    done.close();
    require(bool(done), "Could not record proof-arm completion");
    std::cout << "Completed " << dir.filename().string() << std::endl;
    return before;
}
}

int main(int argc, char** argv)
{
    try {
        if (argc < 5 || argc > 7)
            throw std::invalid_argument(
                "Usage: capability-exercise DEVICE_ARGS EXPECTED_BOARD_DNA SECONDS_PER_STAGE OUTPUT [BUILD_ID [PAUSE_US]]");
        const std::string image_id = argc >= 6 ? argv[5] : "ca08000000000001";
        const bool release_control = image_id == "ca08000000000006";
        const bool pattern = image_id == "ca0800000000face";
        const bool observe = image_id == "ca08000000000003" || image_id == "ca08000000000005"
            || image_id == "ca08000000000007";
        require(image_id == "ca08000000000001" || image_id == "ca08000000000002"
                    || image_id == "ca08000000000004" || release_control || observe || pattern,
                "Use a Mixed N=8 proof build ID from the pinned manifest");
        const uint64_t build_id = std::stoull(image_id, nullptr, 16);
        const auto expected_dna = board_identity::parse(argv[2]);
        size_t consumed = 0;
        const std::string interval(argv[3]);
        const bool short_windows = interval == "qualify-live-short" || interval == "qualify-live-short-ordinary-off";
        const bool ordinary_off = interval == "qualify-live-ordinary-off"
            || interval == "qualify-live-short-ordinary-off";
        const bool qualify_live = interval == "qualify-live" || ordinary_off || short_windows;
        require(!pattern || (qualify_live && !ordinary_off && !short_windows),
                "Use six live 600-second windows with the pattern image");
        const bool live_audit = qualify_live || interval == "measure-long-continuity";
        const bool counters_only = live_audit || interval == "measure-long-counters";
        const bool qualify_raw = interval == "qualify-long";
        const bool qualification = counters_only || qualify_raw;
        const int windows = short_windows ? 10 : ((qualify_raw || qualify_live) ? 6 : 1);
        const auto duration = qualification ? (short_windows ? 60 : 600) : std::stoul(interval, &consumed);
        require(qualification || (consumed == interval.size() && duration >= 1 && duration <= 20),
                "Use 1 to 20 seconds per stage");
        require(!qualification || !observe, "Use the timing-clean control for long qualification");

        const std::string pause_arg = argc == 7 ? argv[6] : "";
        require(argc < 7 || (observe && !qualification
                    && (pause_arg == "1000" || pause_arg == "5000" || pause_arg == "10000")),
                "Application pause needs a short observer run and 1000, 5000 or 10000 microseconds");
        const auto pause = std::chrono::microseconds(argc == 7 ? std::stoi(pause_arg) : 0);

        uhd::device_addr_t args(argv[1]);
        args["master_clock_rate"] = release_control ? "56000000" : "16000000";
        args["enable_user_regs"] = "";
        const char* board_env = std::getenv("B210_CAPABILITY_BOARD");
        const std::string board = board_env ? board_env : "board2";
        require(board == "board1" || board == "board2", "Unknown board label");
        const auto radio = Radio::make(args);
        board_identity::require(radio, board, expected_dna);
        const std::array<Regs, 2> regs{radio->get_user_settings_iface(0), radio->get_user_settings_iface(1)};
        require(regs[0] && regs[1] && regs[0]->peek64(24) == build_id && regs[1]->peek64(24) == build_id,
                "Wrong FPGA build for the Mixed N=8 exercise");
        const auto verify_startup = [&](double rate) {
            for (int check = 0; check < 12; ++check) {
                require(radio->get_master_clock_rate() == rate
                            && regs[0]->peek64(24) == build_id && regs[1]->peek64(24) == build_id,
                        "FPGA identity or master clock changed during startup");
                std::this_thread::sleep_for(250ms);
            }
        };
        if (!release_control) {
            verify_startup(16e6);
            radio->set_master_clock_rate(radio_rate);
        }
        verify_startup(radio_rate);
        for (size_t channel = 0; channel < regs.size(); ++channel) {
            radio->set_rx_antenna("RX2", channel);
            radio->set_rx_freq(100e6, channel);
            radio->set_rx_gain(25, channel);
        }

        const auto dir = std::filesystem::path(argv[4]);
        const auto stage = std::chrono::seconds(duration);
        if (qualification) {
            (void)run_arm(radio, regs, !ordinary_off, false, stage, dir / "qualification", nullptr, windows, counters_only, live_audit, {}, pattern);
            return 0;
        }
        const auto first_arm = run_arm(radio, regs, false, observe, stage, dir / "ordinary-off", nullptr, 0, false, false, pause);
        (void)run_arm(radio, regs, true, observe, stage, dir / "ordinary-1msps", &first_arm, 0, false, false, pause);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
