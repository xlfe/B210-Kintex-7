# Run from a new output directory with the desired Vivado launcher.
if {$argc != 0} {
    error "Usage: vivado -mode batch -source report-xpm-fifo.tcl"
}

set repo [file dirname [file dirname [file normalize [info script]]]]
set reference [file join $repo tests rtl reference_xpm_fifo.sv]
foreach size {0 11} {
    read_verilog -sv $reference
    synth_design -mode out_of_context -top reference_xpm_fifo \
        -part xc7k325tffg676-2 -generic SIZE=$size
    report_utilization -file fifo-size-${size}-synth-utilisation.rpt
    close_project
}
