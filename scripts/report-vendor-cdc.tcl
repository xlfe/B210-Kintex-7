# Run from an isolated output directory with a matching Vivado version.
if {$argc != 1} {
    error "Usage: vivado -mode batch -source report-vendor-cdc.tcl -tclargs routed.dcp"
}

set checkpoint [file normalize [lindex $argv 0]]
open_checkpoint $checkpoint
report_utilization -file utilization-routed.rpt
report_utilization -hierarchical -file utilization-hierarchical.rpt
report_cdc -details -file cdc.rpt
report_clock_interaction -file clock-interaction.rpt
report_exceptions -ignored -file ignored-exceptions.rpt
report_bus_skew -file bus-skew.rpt
report_timing_summary -report_unconstrained -file timing-coverage.rpt
close_design
