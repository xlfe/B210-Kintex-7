# Audit first-stage PPS exceptions and the timed radio-domain output.
if {$argc != 1 && ($argc != 2 || [lindex $argv 1] ne "reference")} {
    error "Usage: vivado -mode batch -source report-f4b-pps.tcl -tclargs routed.dcp ?reference?"
}
open_checkpoint [lindex $argv 0]

proc check_synchroniser {from name count {scope b200_core/pps_logic}} {
    set base "$scope/$name/synchronizer_false_path"
    set filter [format {NAME =~ %s/stages[0].value_reg[0][*]/D} $base]
    set pins [get_pins -hierarchical -filter $filter]
    if {[llength $pins] != $count} {
        error "Expected $count first-stage pins in $name, got [llength $pins]"
    }
    set evidence [open "$name.rpt" w]
    foreach pin $pins {
        set first [get_cells -of_objects $pin]
        set first_q [get_pins -of_objects $first -filter {REF_PIN_NAME == Q}]
        set second_d [all_fanout -flat -endpoints_only -from $first_q]
        if {[llength $second_d] != 1 || [get_property REF_PIN_NAME $second_d] ne "D"} {
            error "Unexpected first-stage fan-out at $pin: $second_d"
        }
        set second [get_cells -of_objects $second_d]
        foreach flop [list $first $second] {
            if {![get_property ASYNC_REG $flop]} {
                error "Missing ASYNC_REG at $flop"
            }
        }
        set input_report [report_timing -from $from -to $pin -max_paths 1 -return_string]
        if {![regexp {Timing Exception:[[:blank:]]+False Path} $input_report]} {
            error "Missing first-stage false path at $pin"
        }
        puts $evidence $input_report
        set paths [get_timing_paths -from $first -to $second_d -max_paths 1]
        if {[llength $paths] != 1 ||
            [get_property SLACK $paths] < 0 || [get_property SLACK $paths] >= Inf} {
            error "Untimed or failing interstage path at $second_d"
        }
        puts $evidence [report_timing -from $first -to $second_d -max_paths 1 -return_string]
    }
    close $evidence
    puts "F4B_SYNC_PASS $name: $count first-stage exceptions and timed interstage paths"
}

set bus [get_clocks CLK_OUT2_100_gpif_b200_clk_gen]
check_synchroniser [get_ports PPS_IN_INT] gps_sync 1
check_synchroniser [get_ports PPS_IN_EXT] external_sync 1
check_synchroniser $bus internal_sync 1
check_synchroniser $bus select_sync 4
if {$argc == 2} {
    check_synchroniser [get_ports PPS_IN_INT] reference_gnss_sync 1 b200_core/reference_monitor
}

set output [get_cells -hierarchical -filter {NAME == b200_core/pps_logic/selected_pps_reg}]
set inputs [get_pins -hierarchical -filter {NAME =~ b200_core/radio_*/timekeeper/pps_del_reg/D}]
if {[llength $output] != 1 || ![llength $inputs]} {
    error "Missing registered PPS source or timekeeper inputs"
}
set evidence [open timekeeper-pps.rpt w]
foreach pin $inputs {
    set paths [get_timing_paths -from $output -to $pin -max_paths 1]
    if {[llength $paths] != 1 ||
        [get_property SLACK $paths] < 0 || [get_property SLACK $paths] >= Inf} {
        error "Untimed or failing PPS path to $pin"
    }
    puts $evidence [report_timing -from $output -to $pin -max_paths 1 -return_string]
}
close $evidence
puts "F4B_TIMEKEEPER_PASS [llength $inputs] timed physical timekeeper PPS endpoint(s)"
close_design
