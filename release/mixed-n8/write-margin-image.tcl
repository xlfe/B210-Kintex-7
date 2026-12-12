if {$argc != 1} { error "Supply the audited routed checkpoint" }
open_checkpoint [lindex $argv 0]
if {[llength [get_timing_paths -delay_type max -slack_lesser_than 0 -max_paths 1]] ||
    [llength [get_timing_paths -delay_type min -slack_lesser_than 0 -max_paths 1]]} {
    error "The routed image has failing timing paths"
}
write_bitstream -force -bin_file b200.bit
close_design
