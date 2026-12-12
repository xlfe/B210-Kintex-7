# Audit the bus/radio crossing constraints on a routed checkpoint.
if {$argc != 1 && ($argc != 2 || [lindex $argv 1] ne "reference")} {
    error "Usage: vivado -mode batch -source report-f3a-crossings.tcl -tclargs routed.dcp ?reference?"
}
set reference [expr {$argc == 2}]
set expected_constraints [expr {20 + 2 * $reference}]
set expected_paths [expr {66 + 5 * $reference}]
open_checkpoint [lindex $argv 0]
set bus [get_clocks CLK_OUT2_100_gpif_b200_clk_gen]
set radios [get_clocks {codec_data_clk_p rx_clk_mimo_bufr}]
if {[llength $bus] != 1 || [llength $radios] != 2} {
    error "Expected one bus clock and two mutually exclusive radio clocks"
}
report_exceptions -coverage -file exception-coverage.rpt
report_exceptions -ignored -file ignored-exceptions.rpt
report_bus_skew -file bus-skew.rpt
set coverage_file [open exception-coverage.rpt r]
set coverage [read $coverage_file]
close $coverage_file
if {[regexp -all -line {^[[:space:]]*[0-9]+[[:space:]]+Max Delay Datapath Only} $coverage] != $expected_constraints} {
    error "Expected $expected_constraints covered FIFO max-delay exceptions"
}
set skew_file [open bus-skew.rpt r]
set skew [read $skew_file]
close $skew_file
if {[regexp -all {Slack \(MET\)} $skew] != $expected_constraints || [string match {*Slack (VIOLATED)*} $skew]} {
    error "Expected all $expected_constraints FIFO bus-skew checks to pass"
}
set ignored_file [open ignored-exceptions.rpt r]
set ignored [read $ignored_file]
close $ignored_file
if {[string first "No ignored timing exceptions found." $ignored] < 0} {
    error "An exception is overridden or ignored"
}
set output [open gray-crossings.tsv w]
puts $output "source_clock\tdestination_clock\tstartpoint\tendpoint\trequirement_ns\tslack_ns"
foreach radio $radios {
    foreach pair [list [list $bus $radio] [list $radio $bus]] {
        lassign $pair from to
        set paths [get_timing_paths -from $from -to $to -delay_type max -max_paths 1000 -nworst 1]
        if {[llength $paths] != $expected_paths} {
            error "Expected $expected_paths active Gray-pointer endpoints from $from to $to, got [llength $paths]"
        }
        # When no timed paths exist, Vivado may return excluded paths.
        # The report marks those paths with infinite slack.
        set hold_report [report_timing -from $from -to $to -delay_type min -max_paths 1 -return_string]
        if {[regexp -line {^Slack \((MET|VIOLATED)\)} $hold_report]} {
            error "Unexpected timed inter-clock hold path from $from to $to"
        }
        set min_slack 1e6
        set reference_paths 0
        foreach path $paths {
            set source [get_property STARTPOINT_PIN $path]
            set target [get_property ENDPOINT_PIN $path]
            if {[string match b200_core/reference_readback/observations/* $target]} {
                if {![string match b200_core/reference_readback/observations/* $source]} {
                    error "Reference pointer crosses from an unexpected FIFO: $source"
                }
                incr reference_paths
            }
            set requirement [get_property REQUIREMENT $path]
            set slack [get_property SLACK $path]
            if {![regexp {/src_gray_ff_reg[^/]+/[CQ]$} $source] ||
                ![string match */dest_graysync_ff_reg*/D $target]} {
                error "Unexpected timed bus/radio crossing from $source to $target"
            }
            set limit [expr {$from eq $bus ? 10.0 : 16.276}]
            if {$slack < 0 || abs($requirement - $limit) > 0.001} {
                error "Invalid Gray-pointer timing requirement or slack at $target"
            }
            set min_slack [expr {min($slack, $min_slack)}]
            puts $output [join [list $from $to $source $target $requirement $slack] "\t"]
        }
        if {$reference_paths != 5 * $reference} {
            error "Unexpected reference FIFO endpoint count from $from to $to: $reference_paths"
        }
        puts "F3A_GRAY_PASS $from -> $to, $expected_paths endpoints, worst slack $min_slack ns"
    }
}
close $output
close_design
