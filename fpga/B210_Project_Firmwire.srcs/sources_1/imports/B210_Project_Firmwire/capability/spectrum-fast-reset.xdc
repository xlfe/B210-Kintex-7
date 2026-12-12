# Time the synchroniser stages and the output register normally. The two
# first-stage inputs receive independent, asynchronous clock-status levels.
set_false_path -to [get_pins -hierarchical -regexp {^spectrum_fast_reset/(bus_ready_sync|spectrum_lock_sync)/synchronizer_false_path/stages\[0\]\.value_reg\[0\]\[0\]/D$}]
