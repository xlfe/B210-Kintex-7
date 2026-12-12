# Bus/radio CDC. FIFO Generator already constrains the Gray-pointer
# datapaths and bus skew in its scoped XDC. Keep the clock-pair timing
# paths enabled so those constraints are effective.
set bus_cdc_clock [get_clocks -of_objects [get_pins gen_clks/inst/mmcm_adv_inst/CLKOUT1]]
set radio_cdc_clocks [get_clocks {codec_data_clk_p rx_clk_mimo_bufr}]

# Reset, time-sync and MIMO crossings end at the first synchronizer
# stage. Timing between synchronizer stages stays enabled.
set_false_path -from $bus_cdc_clock -to [get_pins -hierarchical -filter {
    NAME =~ b200_core/radio_*/ctrl_fifo/o_rst_sync_i/synchronizer_false_path/stages[0].value_reg[0][0]/D ||
    NAME =~ b200_core/radio_*/tx_fifo/o_rst_sync_i/synchronizer_false_path/stages[0].value_reg[0][0]/D ||
    NAME == radio_sync/reset_double_sync/synchronizer_false_path/stages[0].value_reg[0][0]/D ||
    NAME == b200_core/time_sync_synchronizer/synchronizer_false_path/stages[0].value_reg[0][0]/D ||
    NAME == b200_io_i0/synchronizer_mimo/synchronizer_false_path/stages[0].value_reg[0][0]/D
}]
set_false_path -from $radio_cdc_clocks -to [get_pins -hierarchical -filter {
    NAME =~ b200_core/radio_*/resp_fifo/o_rst_sync_i/synchronizer_false_path/stages[0].value_reg[0][0]/D ||
    NAME =~ b200_core/radio_*/rx_fifo/o_rst_sync_i/synchronizer_false_path/stages[0].value_reg[0][0]/D ||
    NAME =~ b200_core/radio_*/vita_time_fifo/o_rst_sync_i/synchronizer_false_path/stages[0].value_reg[0][0]/D
}]

# Preserve the existing front-end mode exceptions.
set_false_path -from $bus_cdc_clock -to [get_pins -hierarchical -filter {
    NAME =~ fe0_gpio_reg[*]/D ||
    NAME =~ fe1_gpio_reg[*]/D
}]

# The GNSS module supplies an asynchronous serial input. Time all
# stages after the first synchronizer data pin in the bus domain.
set_false_path -from [get_ports gps_txd] -to [get_pins -hierarchical -filter {
    NAME == gps_uart_input_sync/synchronizer_false_path/stages[0].value_reg[0][0]/D
}]

# Only the PPS synchroniser inputs are asynchronous. Time their
# subsequent stages and the entire PPS mux and timekeeper in radio_clk.
set_false_path -from [get_ports PPS_IN_INT] -to [get_pins -hierarchical -filter {
    NAME == b200_core/pps_logic/gps_sync/synchronizer_false_path/stages[0].value_reg[0][0]/D
}]
set_false_path -from [get_ports PPS_IN_EXT] -to [get_pins -hierarchical -filter {
    NAME == b200_core/pps_logic/external_sync/synchronizer_false_path/stages[0].value_reg[0][0]/D
}]
set_false_path -from $bus_cdc_clock -to [get_pins -hierarchical -filter {
    NAME == b200_core/pps_logic/internal_sync/synchronizer_false_path/stages[0].value_reg[0][0]/D ||
    NAME =~ b200_core/pps_logic/select_sync/synchronizer_false_path/stages[0].value_reg[0][*]/D
}]

# The reference counter independently samples the raw GNSS PPS on bus_clk.
set_false_path -from [get_ports PPS_IN_INT] -to [get_pins -hierarchical -filter {
    NAME == b200_core/reference_monitor/reference_gnss_sync/synchronizer_false_path/stages[0].value_reg[0][0]/D
}]
