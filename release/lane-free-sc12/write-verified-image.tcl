open_checkpoint b200_routed.dcp
if {[llength [get_timing_paths -delay_type max -slack_lesser_than 0 -max_paths 1]] ||
    [llength [get_timing_paths -delay_type min -slack_lesser_than 0 -max_paths 1]]} {
    error "Routed SC12 candidate has failing timing paths"
}
write_bitstream -force -bin_file b200.bit
exit
