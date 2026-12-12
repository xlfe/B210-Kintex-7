# Run in an isolated directory after generating both coefficient memories.
if {$argc != 2} {
    error "Usage: vivado -mode batch -source synth-spectrum-core.tcl -tclargs repository coefficients"
}
lassign $argv repo coefficients
set dsp [file join $repo fpga B210_Project_Firmwire.srcs sources_1 imports B210_Project_Firmwire lib dsp]
read_verilog -sv [glob [file join $dsp b210_spectrum_*.v]]
foreach mem {spectrum_window spectrum_twiddle} {
    read_mem [file join $coefficients $mem.mem]
}
synth_design -mode out_of_context -top b210_spectrum_analyser -part xc7k325tffg676-2
create_clock -name radio -period 16.276 [get_ports clk]
report_utilization -file utilization.rpt
report_timing_summary -report_unconstrained -file timing.rpt
write_checkpoint -force spectrum-core-synth.dcp
