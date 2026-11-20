#!/bin/bash
SRC="D:/VC/MotionBeat/firmware/sf32lb52/src"
TEST="D:/VC/MotionBeat/firmware/sf32lb52/tests/pc_gesture"
OUT="/tmp/mb_tests"
mkdir -p "$OUT"

COMMON="$SRC/gesture_model.c $SRC/gesture_features.c $SRC/gesture_infer.c"
RT_SRC="$COMMON $SRC/gesture_rt.c"
SM_SRC="$RT_SRC $SRC/gesture_state_machine.c"

echo "=== C Test Suite ==="

run_test() {
    local name=$1
    local out=$2
    shift 2
    gcc -std=c99 -lm -I"$SRC" -I"$TEST" "$@" -o "$OUT/$out" 2>&1
    if [ $? -eq 0 ]; then
        "$OUT/$out" 2>&1 | tail -5
    else
        echo "COMPILE FAILED: $name"
    fi
    echo "---"
}

run_test "test_gesture_pc" "test_pc" $COMMON "$TEST/test_gesture_pc.c"
run_test "test_gesture_rt" "test_rt" $RT_SRC "$TEST/test_gesture_rt.c"
run_test "test_gesture_state_machine" "test_sm" $SM_SRC "$TEST/test_gesture_state_machine.c"
run_test "test_gesture_sm_boundary" "test_smb" $SM_SRC "$TEST/test_gesture_sm_boundary.c"
run_test "test_gesture_sm_reliability" "test_smr" $SM_SRC "$TEST/test_gesture_sm_reliability.c"
run_test "test_concurrency" "test_conc" $SM_SRC "$SRC/mb_proto.c" "$TEST/test_concurrency.c"
run_test "test_action_event" "test_ae" $SM_SRC "$SRC/mb_proto.c" "$TEST/test_action_event.c"

echo "=== All C tests done ==="
