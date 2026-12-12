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
launch_runs impl_1 -to_step route_design -jobs 28 -scripts_only
execute_run impl_1 b200_routed.dcp
set routed [file join [get_property DIRECTORY [get_runs impl_1]] b200_routed.dcp]
close_project
open_checkpoint $routed
write_bitstream -force -bin_file b200.bit
report_timing_summary -report_unconstrained -file timing-coverage.rpt
report_cdc -details -file cdc.rpt
report_exceptions -ignored -file ignored-exceptions.rpt
report_utilization -file utilization-routed.rpt
