# Record timing coverage for the inherited vendor and new spectrum FIFOs.
if {$argc < 1 || $argc > 2} {
    error "Usage: vivado -mode batch -source report-c2a-crossings.tcl -tclargs routed.dcp ?path_limit?"
}
set limit 2000
if {$argc == 2} {
    set limit [lindex $argv 1]
    if {![string is integer -strict $limit] || $limit < 1} {
        error "The optional path limit must be a positive integer"
    }
}
open_checkpoint [lindex $argv 0]
set bus [get_clocks CLK_OUT2_100_gpif_b200_clk_gen]
set radios [get_clocks {codec_data_clk_p rx_clk_mimo_bufr}]
if {[llength $bus] != 1 || [llength $radios] != 2} {
    error "Expected one bus clock and two mutually exclusive radio clocks"
}
report_exceptions -coverage -file exception-coverage.rpt
report_exceptions -ignored -file ignored-exceptions.rpt
report_bus_skew -file bus-skew.rpt
set out [open timed-crossings.txt w]
puts $out "source_clock\tdestination_clock\ttype\tstartpoint\tendpoint\trequirement_ns\tslack_ns"
foreach radio $radios {
    foreach pair [list [list $bus $radio] [list $radio $bus]] {
        lassign $pair from to
        foreach delay_type {max min} {
            set paths [get_timing_paths -from $from -to $to -delay_type $delay_type -max_paths $limit -nworst 1]
            if {[llength $paths] == $limit} {
                error "Crossing report hit its path limit"
            }
            foreach path $paths {
                puts $out [join [list $from $to $delay_type [get_property STARTPOINT_PIN $path] \
                    [get_property ENDPOINT_PIN $path] [get_property REQUIREMENT $path] \
                    [get_property SLACK $path]] "\t"]
            }
        }
    }
}
close $out
close_design
