#!/usr/bin/env bash
set -euo pipefail

read -r idx mut < input.txt

cat > eq.ys << EOF
read_rtlil ../../database/design.il
expose -cut t:RM_IHPSG13_1P_1024x32_c2_bm_bist %co1
delete t:RM_IHPSG13_1P_1024x32_c2_bm_bist
rename tt_um_chronio gold

read_rtlil ../../database/design.il
${mut}
expose -cut t:RM_IHPSG13_1P_1024x32_c2_bm_bist %co1
delete t:RM_IHPSG13_1P_1024x32_c2_bm_bist
rename tt_um_chronio gate

equiv_make gold gate equiv
hierarchy -top equiv
equiv_struct -icells
equiv_simple -short -seq 1
equiv_induct -seq 5
equiv_status -assert
EOF

if timeout 75s yosys -ql eq.log eq.ys; then
  echo "${idx} PASS" > output.txt
else
  echo "${idx} FAIL" > output.txt
fi
