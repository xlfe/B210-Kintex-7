if {$argc != 2} {
    error "Usage: export_halfbands.tcl <repository> <bench directory>"
}
lassign $argv repo bench
foreach name {hbdec1 hbdec2} {
    read_verilog [file join $repo fpga top b200 coregen_dsp "$name.v"]
    read_edif [file join $repo fpga top b200 coregen_dsp "$name.edif"]
}
read_verilog [file join $bench halfband_impulse_dut.v]
synth_design -mode out_of_context -top halfband_impulse_dut -part xc7k325tffg676-2
if {[llength [get_cells -hierarchical -filter {IS_BLACKBOX == 1}]]} {
    error "Unlinked halfband IP in simulation netlist"
}
write_verilog -force -mode funcsim halfband_netlist.v
