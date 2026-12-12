// Exercise the patched UHD demultiplexer with Ettus's mock transport.
#include <uhdlib/usrp/common/recv_packet_demuxer_3000.hpp>
#include "mock_zero_copy.hpp"
#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>

int main()
{
    using packet_info = uhd::transport::vrt::if_packet_info_t;
    constexpr uint32_t stock_sid = 0x90;
    constexpr uint32_t copy_sid = 0xc0;
    constexpr auto link = packet_info::LINK_TYPE_CHDR;
    auto transport = std::make_shared<mock_zero_copy>(link);
    auto demux = uhd::usrp::recv_packet_demuxer_3000::make(transport);
    auto stock = demux->make_proxy(stock_sid);
    demux->register_copy_sid(copy_sid);

    auto append = [&](uint32_t sid, uint32_t value) {
        packet_info packet;
        packet.link_type = link;
        packet.packet_type = packet_info::PACKET_TYPE_DATA;
        packet.has_sid = true;
        packet.sid = sid;
        packet.num_payload_words32 = 1;
        transport->push_back_recv_packet<uint32_t, uhd::ENDIANNESS_LITTLE>(
            packet, {value});
    };
    auto read_copy_marker = [&](uint32_t expected) {
        const auto bytes = demux->poll_copy_sid(copy_sid, false);
        assert(bytes.size() == 3 * sizeof(uint32_t));
        uint32_t marker = 0;
        std::memcpy(&marker, bytes.data() + 2 * sizeof(marker), sizeof(marker));
        assert(marker == expected);
    };

    // More than eight reports arrive while the normal streamer pumps USB.
    for (uint32_t marker = 0; marker < 10; ++marker) {
        append(copy_sid, marker);
    }
    append(stock_sid, 42);
    auto received = stock->get_recv_buff(0.1);
    assert(received && received->size() == 3 * sizeof(uint32_t));
    assert(received->cast<const uint32_t*>()[2] == 42);
    received.reset();
    for (uint32_t marker = 0; marker < 8; ++marker) {
        read_copy_marker(marker);
    }
    assert(demux->poll_copy_sid(copy_sid, false).empty());

    // Polling can pump USB without consuming a normal streamer's packet.
    append(stock_sid, 43);
    assert(demux->poll_copy_sid(copy_sid, true).empty());
    received = stock->get_recv_buff(0);
    assert(received && received->cast<const uint32_t*>()[2] == 43);
    received.reset();
    append(copy_sid, 44);
    assert(!demux->poll_copy_sid(copy_sid, true).empty());
    std::cout << "Patched receive demultiplexer queue and stock stream checks passed\n";
}
