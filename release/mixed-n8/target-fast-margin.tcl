if {$argc != 1} { error "Supply the routed Mixed N=8 checkpoint" }
set_param general.maxThreads 8
open_checkpoint [lindex $argv 0]
set fast [get_clocks spectrum_fast_raw]
if {[llength $fast] != 1} { error "Missing spectrum fast clock" }
# Tighten only same-clock setup paths during physical optimisation.
set_clock_uncertainty -setup -from $fast -to $fast 0.100
phys_opt_design -directive AggressiveExplore
# Report and archive timing with the original user uncertainty.
set_clock_uncertainty -setup -from $fast -to $fast 0.000
report_timing_summary -file target-timing.rpt
report_route_status -file target-route-status.rpt
write_checkpoint -force target-routed.dcp
close_design
