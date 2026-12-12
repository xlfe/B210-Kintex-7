# Apply only parent placements that match a primitive name/type/init.
if {$argc != 4} { error "Supply optimised DCP, parent placements, LUT pin maps and control routes" }
open_checkpoint [lindex $argv 0]
set candidates [dict create]
foreach cell [get_cells -hier -filter {IS_PRIMITIVE == 1 && (
    NAME =~ slave_fifo32/* || NAME =~ gen_clks/* || NAME =~ b200_core/extension_rx_mux/* ||
    NAME =~ b200_core/extension_sources/* || NAME =~ b200_core/extra_rx_buff/* || NAME == ODDR_U
)}] {
    dict set candidates [get_property NAME $cell] $cell
}
set applied 0
set skipped 0
proc keep_parent_placement {name reference init placement} {
    global candidates applied skipped
    if {![regexp {^(FD|LUT|ODDR|BUFG|IBUF|OBUF|MMCME2)} $reference]
            || ![regexp {^(slave_fifo32/[^/]+$|gen_clks/|ODDR_U$|slave_fifo32/.*(o_tvalid_i_2__11|srlc32e_i_2__7|gpif_data_out\[[0-9]+\]_i_1)$|b200_core/extension_(rx_mux|sources)/[^/]+$|b200_core/extra_rx_buff/)} $name]
            || ![dict exists $candidates $name]} {
        incr skipped
        return
    }
    set cell [dict get $candidates $name]
    if {[get_property REF_NAME $cell] ne $reference ||
        ($init ne "" && [get_property INIT $cell] ne $init)} {
        incr skipped
        return
    }
    set bel_applied 0
    if {[catch {
        set_property BEL [dict get $placement BEL] $cell
        set bel_applied 1
        set_property LOC [dict get $placement LOC] $cell
    } message]} {
        if {![regexp {is occupied|Routing contention at pips element} $message]} { error $message }
        if {$bel_applied} { reset_property BEL $cell }
        puts "PARENT_PLACEMENT_REJECTED $name $message"
        incr skipped
        return
    }
    if {[dict exists $placement LOCK_PINS]} {
        set_property LOCK_PINS [dict get $placement LOCK_PINS] $cell
    }
    incr applied
}
source [lindex $argv 1]
puts "PARENT_PLACEMENT applied=$applied skipped=$skipped"
set locked 0
proc keep_parent_lut_pins {name reference init loc bel mapping drivers} {
    global candidates locked
    if {![dict exists $candidates $name]} { return }
    set cell [dict get $candidates $name]
    if {[get_property REF_NAME $cell] ne $reference || [get_property INIT $cell] ne $init ||
        [get_property LOC $cell] ne $loc || [get_property BEL $cell] ne $bel} { return }
    set physical_map {}
    dict for {logical physical} $mapping {
        set input [get_pins -quiet -of_objects $cell -filter "NAME == \"$name/$logical\""]
        if {[llength $input] != 1} { return }
        set net [get_nets -quiet -segments -of_objects $input]
        set actual_source [get_pins -quiet -leaf -of_objects $net -filter {DIRECTION == OUT}]
        if {[lsort $actual_source] ne [dict get $drivers $logical]} { return }
        lappend physical_map "$logical:$physical"
    }
    set_property LOCK_PINS $physical_map $cell
    incr locked
}
source [lindex $argv 2]
puts "PARENT_LUT_LOCK_PINS applied=$locked"
place_design
phys_opt_design
write_checkpoint -force b200_placed.dcp
set restore {}
set branches {}
set addresses 0
proc route_leaf_paths {prefix tree} {
    set paths {}
    foreach node $tree {
        if {[llength $node] > 1} {
            set paths [concat $paths [route_leaf_paths $prefix $node]]
        } else {
            lappend prefix $node
        }
    }
    lappend paths $prefix
    return $paths
}
proc keep_parent_route {pin_name loc bel expected route} {
    global restore branches addresses
    set pin [get_pins -quiet -hier -filter "NAME == \"$pin_name\""]
    if {[llength $pin] != 1} { return }
    set net [get_nets -of_objects $pin]
    if {[llength $net] != 1} { return }
    set driver [get_cells -of_objects $pin]
    if {[get_property LOC $driver] ne $loc || [get_property BEL $driver] ne $bel} { return }
    set actual [dict create]
    foreach leaf [get_pins -leaf -of_objects [get_nets -segments -of_objects $pin]] {
        set cell [get_cells -of_objects $leaf]
        dict set actual [get_property NAME $leaf] [list [get_property LOC $cell] \
            [get_property BEL $cell] [lsort [get_property NAME [get_bel_pins -of_objects $leaf]]]]
    }
    set complete [expr {[lsort [dict keys $expected]] eq [lsort [dict keys $actual]]}]
    if {$complete} {
        dict for {leaf binding} $expected {
            if {[dict get $actual $leaf] ne $binding} {
                set complete 0
                break
            }
        }
    }
    if {$complete} {
        puts "PARENT_ROUTE_ELIGIBLE $pin_name"
        lappend restore [list $net $route]
        if {[regexp {^slave_fifo32/fifoadr_reg\[[01]\]/Q$} $pin_name]} { incr addresses }
        return
    }
    if {[regexp {^slave_fifo32/fifoadr_reg\[[01]\]/Q$} $pin_name]} {
        set port_list {}
        dict for {leaf binding} $expected {
            if {[regexp {^GPIF_CTL[0-9]+_OBUF_inst/I$} $leaf]} {
                lappend port_list $leaf
            }
        }
        if {[llength $port_list] != 1} { error "Expected a single OBUF on $pin_name" }
        set port [lindex $port_list 0]
        if {![dict exists $actual $port] || [dict get $actual $port] ne [dict get $expected $port]} {
            error "fifoadr OBUF changed binding on $pin_name"
        }
        set found {}
        foreach path [route_leaf_paths {} $route] {
            if {[regexp {/RIOI_O[0-9]$} [lindex $path end]]} { lappend found $path }
        }
        if {[llength $found] != 1} { error "Expected an unambiguous output branch on $pin_name" }
        puts "PARENT_BRANCH_ELIGIBLE $pin_name $port"
        lappend branches [list $net [list [lindex $found 0]]]
        incr addresses
        return
    }
    puts "PARENT_ROUTE_INELIGIBLE $pin_name"
}
source [lindex $argv 3]
puts "PARENT_ROUTE_COUNTS full=[llength $restore] partial=[llength $branches]"
if {[llength $restore] < 5} { error "Too few matching complete parent control routes" }
if {$addresses != 2} { error "Expected to preserve both parent fifoadr output branches" }
foreach item $branches {
    lassign $item net route
    set_property FIXED_ROUTE $route $net
}
foreach item $restore {
    lassign $item net route
    set_property FIXED_ROUTE $route $net
    set_property IS_ROUTE_FIXED true $net
}
route_design
foreach item $restore {
    lassign $item net expected
    if {[get_property ROUTE $net] ne $expected} {
        error "Vivado changed the fixed route for $net"
    }
}
foreach item $branches {
    lassign $item net expected
    set wanted [lindex $expected 0]
    if {$wanted ni [route_leaf_paths {} [get_property ROUTE $net]]} {
        error "Vivado changed the parent fifoadr output branch for $net"
    }
    puts "PARENT_BRANCH_PRESERVED $net"
}
report_route_status -file b200_route_status_routed.rpt
report_timing_summary -file b200_timing_summary_routed.rpt
report_utilization -file b200_utilization_routed.rpt
write_checkpoint -force b200_routed.dcp
