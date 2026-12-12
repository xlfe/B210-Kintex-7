if {[version -short] ne "2024.1"} {
    error "Vivado 2024.1 required, found [version -short]"
}
set target xc7k325tffg676-2
if {[llength [get_parts -quiet $target]] == 0} {
    error "The Vivado installation does not provide the required part $target"
}
open_project [file join [pwd] fpga B210_Project_Firmwire.xpr]
launch_runs synth_1 -jobs 28
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
    error "Synthesis failed: [get_property STATUS [get_runs synth_1]]"
}
launch_runs impl_1 -to_step write_bitstream -jobs 28
wait_on_run impl_1
set output [file join [get_property DIRECTORY [get_runs impl_1]] b200.bin]
if {[get_property PROGRESS [get_runs impl_1]] ne "100%" || ![file isfile $output]} {
    error "Bitstream generation failed: [get_property STATUS [get_runs impl_1]]"
}
file copy $output [file join [pwd] rebuilt.bin]
