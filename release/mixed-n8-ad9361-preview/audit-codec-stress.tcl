# Timing stress model for 1.8 V CMOS DDR. The 4.5 ns programmed
# delay is nominal. Allocate 0.25 ns in either direction for the
# unmeasured differential board and delay variation.
set rx_data [get_ports {rx_codec_d[*]}]
set rx_frame [get_ports rx_frame_p]
set tx_signals [get_ports {tx_codec_d[*] tx_frame_p}]
foreach {ports latest} [list $rx_data 6.25 $rx_frame 5.75] {
    set_input_delay -clock codec_data_clk_p -max $latest $ports
    set_input_delay -clock codec_data_clk_p -min 4.25 $ports
    set_input_delay -clock codec_data_clk_p -clock_fall -add_delay -max $latest $ports
    set_input_delay -clock codec_data_clk_p -clock_fall -add_delay -min 4.25 $ports
}
set_output_delay -clock codec_fb_clk -max 5.75 $tx_signals
set_output_delay -clock codec_fb_clk -min 4.25 $tx_signals
set_output_delay -clock codec_fb_clk -clock_fall -add_delay -max 5.75 $tx_signals
set_output_delay -clock codec_fb_clk -clock_fall -add_delay -min 4.25 $tx_signals

# The worst reduction in a nominal 8.138 ns half-cycle is 0.814 ns.
# Apply that allowance to the external paths only. These are the
# worst reported slacks before subtracting the allowance.
foreach delay {min max} {
    set rx_path [get_timing_paths -delay_type $delay -from [concat $rx_data $rx_frame] -max_paths 1]
    set tx_path [get_timing_paths -delay_type $delay -to $tx_signals -max_paths 1]
    if {[llength $rx_path] != 1 || [llength $tx_path] != 1} {
        error "Missing AD9361 paths for $delay timing"
    }
    set rx_slack [get_property SLACK $rx_path]
    set tx_slack [get_property SLACK $tx_path]
    puts "CODEC_STRESS $delay RX=$rx_slack TX=$tx_slack duty_budget=0.814"
    if {$rx_slack < 0.814 || $tx_slack < 0.814} {
        error "AD9361 $delay stress budget exceeded"
    }
}
report_bus_skew -file b200_bus_skew.rpt
report_timing_summary -file b200_stress_timing.rpt
