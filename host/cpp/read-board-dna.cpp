// SPDX-License-Identifier: LGPL-3.0-or-later
#include "board_dna.hpp"
#include <algorithm>

int main(int argc, char** argv)
{
    try {
        const bool health = (argc == 5 || argc == 6) && std::string(argv[4]) == "--health";
        if (argc != 4 && !health)
            throw std::invalid_argument(
                "Usage: read-board-dna DEVICE_ARGS board1|board2 EXPECTED_DNA|enrol [--health [BUILD_ID]]");
        const std::string board = argv[2], expected = argv[3];
        if (board != "board1" && board != "board2")
            throw std::invalid_argument("Expected board1 or board2");
        if (health && expected == "enrol")
            throw std::invalid_argument("Use an enrolled DNA for the health check");
        const std::string build = argc == 6 ? argv[5] : "5c12000000000008";
        if (health && build != "5c12000000000008" && build != "5c12000000000021")
            throw std::invalid_argument("Choose the centred or lane-free SC12 RF build for the health check");
        const auto build_id = std::stoull(build, nullptr, 16);
        const auto dna = expected == "enrol" ? 0 : board_identity::parse(expected);
        uhd::device_addr_t args(argv[1]);
        args["enable_user_regs"] = "";
        auto radio = uhd::usrp::multi_usrp::make(args);
        if (expected == "enrol")
            board_identity::record(board, board_identity::read(radio));
        else
            board_identity::require(radio, board, dna);
        if (health) {
            for (size_t channel : {0, 1}) {
                const auto regs = radio->get_user_settings_iface(channel);
                if (!regs || regs->peek64(24) != build_id)
                    throw std::runtime_error("Load ordinary RX build " + build);
            }
            const auto sensors = radio->get_mboard_sensor_names();
            const bool present = std::find(sensors.begin(), sensors.end(), "gps_locked") != sensors.end();
            std::cout << "{\"build_id\":\"" << build << "\",\"gnss_lock\":";
            if (!present) {
                std::cout << "null}" << std::endl;
            } else {
                const auto locked = radio->get_mboard_sensor("gps_locked").to_bool();
                std::cout << (locked ? "true" : "false") << "}" << std::endl;
            }
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
