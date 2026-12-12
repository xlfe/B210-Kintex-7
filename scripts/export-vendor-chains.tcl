# Synthesize the selected DDC/DUC configuration and export a functional netlist.
if {$argc != 1} {
    error "Usage: vivado -mode batch -source export-vendor-chains.tcl -tclargs repository"
}
set root [file normalize [lindex $argv 0]]
set lib [file join $root fpga B210_Project_Firmwire.srcs sources_1 imports B210_Project_Firmwire lib]
read_verilog [glob [file join $lib dsp *.v]]
read_mem [file join $lib dsp cic_compensation.mem]
read_verilog [file join $lib control setting_reg.v]
read_verilog [file join $lib radio_200 radio_legacy.v]
read_verilog [file join $root tests rtl vendor_chains_dut.v]
foreach name {hbdec1 hbdec2} {
    read_verilog [file join $root fpga top b200 coregen_dsp "$name.v"]
    read_edif [file join $root fpga top b200 coregen_dsp "$name.edif"]
}
synth_design -mode out_of_context -top vendor_chains_dut -part xc7k325tffg676-2
if {[llength [get_cells -hierarchical -filter {IS_BLACKBOX == 1}]] != 0} {
    error "Functional model still contains unlinked black boxes"
}
write_verilog -force -mode funcsim vendor_chains_netlist.v
