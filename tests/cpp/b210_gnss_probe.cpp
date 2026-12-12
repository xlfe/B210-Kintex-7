// Exercise stock UHD gps_ctrl against lines recovered from the FPGA simulation.
#include <uhdlib/usrp/gps_ctrl.hpp>
#include <algorithm>
#include <chrono>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>

class fixture_uart : public uhd::uart_iface
{
public:
    explicit fixture_uart(std::string sentence) : sentence(std::move(sentence)) {}

    void write_uart(const std::string& bytes) override
    {
        if (!probe_started) {
            if (bytes != "*IDN?\r\n")
                throw std::runtime_error("UHD issued an unexpected first probe");
            probe_started = true;
            repeat_sentence();
        }
    }

    std::string read_uart(double timeout) override
    {
        if (sentence_ready) {
            sentence_ready = false;
            return sentence;
        }
        if (timeout > 0)
            std::this_thread::sleep_for(std::chrono::duration<double>(timeout));
        return {};
    }

    void repeat_sentence() { sentence_ready = true; }

private:
    std::string sentence;
    bool probe_started = false;
    bool sentence_ready = false;
};

int main()
{
    std::string gp, gn;
    if (!std::getline(std::cin, gp) || !std::getline(std::cin, gn))
        throw std::runtime_error("Expected two captured UART lines");
    auto gp_uart = std::make_shared<fixture_uart>(gp + "\n");
    auto gps = uhd::gps_ctrl::make(gp_uart);
    if (!gps->gps_detected())
        throw std::runtime_error("Stock UHD missed the GP fixture");
    const auto sensors = gps->get_sensors();
    if (std::find(sensors.begin(), sensors.end(), "gps_gpgga") == sensors.end())
        throw std::runtime_error("UHD did not expose the GGA sensor");
    gp_uart->repeat_sentence();
    if (gps->get_sensor("gps_gpgga").value.find("$GPGGA,") != 0)
        throw std::runtime_error("UHD did not return the captured GGA line");
    gp_uart->repeat_sentence();
    if (!gps->get_sensor("gps_locked").to_bool())
        throw std::runtime_error("UHD did not recognise the fixture fix");
    auto gn_uart = std::make_shared<fixture_uart>(gn + "\n");
    if (uhd::gps_ctrl::make(gn_uart)->gps_detected())
        throw std::runtime_error("An unexpected GN-only detection occurred");
    std::cout << "UHD_GNSS_PASS GP detection, GGA sensor, fix status, GN-only rejection\n";
}
