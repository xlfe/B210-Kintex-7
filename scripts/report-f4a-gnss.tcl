# Audit the F4a input pad and synchroniser in a routed Vivado checkpoint.
if {$argc != 1} {
    error "Usage: vivado -mode batch -source report-f4a-gnss.tcl -tclargs routed.dcp"
}
open_checkpoint [lindex $argv 0]
set uart [get_ports gps_txd]
foreach {property expected} {DIRECTION IN PACKAGE_PIN B14 IOSTANDARD LVCMOS33 PULLTYPE PULLUP} {
    if {[get_property $property $uart] ne $expected} {
        error "Unexpected GNSS pad property $property"
    }
}

set first_d [get_pins -hierarchical -filter {
    NAME == gps_uart_input_sync/synchronizer_false_path/stages[0].value_reg[0][0]/D
}]
if {[llength $first_d] != 1} {
    error "Expected one physical endpoint for the input false path"
}
set first [get_cells -of_objects $first_d]
set first_q [get_pins -of_objects $first -filter {REF_PIN_NAME == Q}]
set second_d [all_fanout -flat -endpoints_only -from $first_q]
if {[llength $second_d] != 1 || [get_property REF_PIN_NAME $second_d] ne "D"} {
    error "The first GNSS synchroniser stage has unexpected fan-out: $second_d"
}
set second [get_cells -of_objects $second_d]
puts "GNSS synchroniser registers: $first -> $second"
foreach stage [list $first $second] {
    if {[llength $stage] != 1 || ![get_property ASYNC_REG $stage]} {
        error "Missing inferred GNSS synchroniser stage or ASYNC_REG: $stage"
    }
    set clock_pin [get_pins -of_objects $stage -filter {REF_PIN_NAME == C}]
    if {[get_clocks -of_objects $clock_pin] ne "CLK_OUT2_100_gpif_b200_clk_gen"} {
        error "GNSS synchroniser stage is not in the bus domain: $stage"
    }
}
set input_report [report_timing -from $uart -to $first_d -max_paths 1 -return_string]
if {![regexp {Timing Exception:[[:blank:]]+False Path} $input_report]} {
    error "GNSS input to the first stage has no false path"
}
set file [open gnss-input.rpt w]
puts $file $input_report
close $file

set paths [get_timing_paths -from $first -to $second_d -max_paths 1]
if {[llength $paths] != 1 ||
    [get_property SLACK $paths] < 0 ||
    [get_property SLACK $paths] >= Inf} {
    error "The GNSS synchroniser interstage path is not timed in the bus clock domain"
}
report_timing -from $first -to $second_d -max_paths 1 -file gnss-interstage.rpt
puts "F4A_GNSS_PAD_PASS B14 LVCMOS33 PULLUP; two stages, interstage slack [get_property SLACK $paths] ns"
close_design
