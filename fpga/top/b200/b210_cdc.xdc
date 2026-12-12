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

# Preserve the existing exceptions for these PPS and front-end mode
# crossings while their CDC behaviour is reviewed separately.
set_false_path -from $bus_cdc_clock -to [get_pins -hierarchical -filter {
    NAME == b200_core/gpsdo_pps_del_reg[0]/D ||
    NAME == b200_core/int_pps_del_reg[0]/D ||
    NAME == b200_core/radio_0/timekeeper/pps_del_reg/D ||
    NAME =~ fe0_gpio_reg[*]/D ||
    NAME =~ fe1_gpio_reg[*]/D
}]
