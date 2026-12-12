# Run from a new output directory containing a copy of the FPGA tree.
if {[version -short] ne "2026.2"} {
    error "Use Vivado 2026.2"
}
if {$argc != 1 || ![regexp {^[0-9a-fA-F]{16}$} [lindex $argv 0]]
        || [lindex $argv 0] eq "0000000000000000"} {
    error "Usage: vivado -mode batch -source rebuild-control-2026.tcl -tclargs build_id_hex"
}
proc execute_run {name artefact} {
    set dir [get_property DIRECTORY [get_runs $name]]
    set cwd [pwd]
    cd $dir
    try {
        exec vivado -mode batch -source b200.tcl -notrace >@stdout 2>@stderr
        if {![file size $artefact]} {
            error "Missing implementation output: $dir/$artefact"
        }
    } finally {
        cd $cwd
    }
}
open_project fpga/B210_Project_Firmwire.xpr
add_files -fileset constrs_1 {fpga/B210_Project_Firmwire.srcs/sources_1/imports/B210_Project_Firmwire/capability/spectrum-fast-reset.xdc}
set_property USED_IN_SYNTHESIS false [get_files {fpga/B210_Project_Firmwire.srcs/sources_1/imports/B210_Project_Firmwire/capability/spectrum-fast-reset.xdc}]
set_property XPM_LIBRARIES {XPM_CDC XPM_MEMORY XPM_FIFO} [current_project]
set clock_ip [get_ips b200_clk_gen]
set_property CONFIG.CLKOUT3_REQUESTED_PHASE -121.5 $clock_ip
generate_target all $clock_ip
set fileset [get_filesets sources_1]
set defines [get_property verilog_define $fileset]
lappend defines "B210_IMAGE_BUILD_ID=64'h[lindex $argv 0]"
set_property verilog_define $defines $fileset
report_ip_status -file ip-status.rpt
set expected_revisions [dict create b200_clk_gen 20 fifo_4k_2clk 16 fifo_short_2clk 16]
foreach ip [get_ips] {
    set name [get_property NAME $ip]
    if {![dict exists $expected_revisions $name] || [get_property IS_LOCKED $ip]} {
        error "Unexpected or locked IP $name"
    }
    set xci [get_property IP_FILE $ip]
    set fd [open $xci r]
    set config [read $fd]
    close $fd
    if {![regexp {"ip_revision":\s*"([0-9]+)"} $config -> revision]
            || $revision != [dict get $expected_revisions $name]} {
        error "Unexpected revision for IP $name"
    }
}
if {[llength [get_ips]] != [dict size $expected_revisions]} {
    error "Missing development-control IP"
}
launch_runs synth_1 -jobs 28 -scripts_only
foreach name {b200_clk_gen fifo_4k_2clk fifo_short_2clk} {
    set run "${name}_synth_1"
    set dir [get_property DIRECTORY [get_runs $run]]
    set cwd [pwd]
    cd $dir
    try {
        exec vivado -mode batch -source "${name}.tcl" -notrace >@stdout 2>@stderr
        if {![file size "${name}.dcp"]} {
            error "Missing IP output: $dir/${name}.dcp"
        }
    } finally {
        cd $cwd
    }
}
execute_run synth_1 b200.dcp
set_property STEPS.PLACE_DESIGN.ARGS.DIRECTIVE Explore [get_runs impl_1]
set_property STEPS.ROUTE_DESIGN.ARGS.DIRECTIVE Explore [get_runs impl_1]
launch_runs impl_1 -to_step route_design -jobs 28 -scripts_only
execute_run impl_1 b200_routed.dcp
set routed [file join [get_property DIRECTORY [get_runs impl_1]] b200_routed.dcp]
close_project
open_checkpoint $routed
set reset_inputs [get_pins -hierarchical -regexp {^spectrum_fast_reset/(bus_ready_sync|spectrum_lock_sync)/synchronizer_false_path/stages\[0\]\.value_reg\[0\]\[0\]/D$}]
if {[llength $reset_inputs] != 2} {
    error "Expected two split-reset synchroniser inputs"
}
report_exceptions -coverage -file reset-exception-coverage.rpt
report_timing_summary -report_unconstrained -file timing-coverage.rpt
report_cdc -details -file cdc.rpt
report_exceptions -ignored -file ignored-exceptions.rpt
report_utilization -hierarchical -file utilization-routed.rpt
report_route_status -file route-status.rpt
report_bus_skew -file bus-skew.rpt
set failing_setup [get_timing_paths -delay_type max -slack_lesser_than 0 -max_paths 1]
set failing_hold [get_timing_paths -delay_type min -slack_lesser_than 0 -max_paths 1]
if {[llength $failing_setup] || [llength $failing_hold]} {
    puts "Full-image timing did not close. See timing-coverage.rpt."
} else {
    write_bitstream -force -bin_file b200.bit
}
