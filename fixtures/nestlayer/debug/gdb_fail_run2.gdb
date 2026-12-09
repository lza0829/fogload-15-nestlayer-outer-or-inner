set pagination off
set confirm off
break outer_decode
break unhex_field
break inner_decode
run
printf "GDB_STAGE outer_entry n=%zu enc=%p out=%p\n", n, enc, out
dump binary memory /workspace/fixtures/nestlayer/debug/mem_fail_run2/gdb_outer_enc.bin enc enc+n
set $outer_n = n
finish
printf "GDB_STAGE outer_exit outer_bytes=%zu\n", $outer_n
dump binary memory /workspace/fixtures/nestlayer/debug/mem_fail_run2/gdb_outer_decoded.bin outer outer+$outer_n
continue
printf "GDB_STAGE unhex_hit hex_chars=%zu\n", hex_chars
continue
printf "GDB_STAGE inner_entry n=%zu enc=%p\n", n, enc
dump binary memory /workspace/fixtures/nestlayer/debug/mem_fail_run2/gdb_inner_enc.bin enc enc+n
set $inner_n = n
finish
printf "GDB_STAGE inner_exit inner_bytes=%zu\n", $inner_n
dump binary memory /workspace/fixtures/nestlayer/debug/mem_fail_run2/gdb_inner_decoded.bin inner inner+$inner_n
continue
quit
