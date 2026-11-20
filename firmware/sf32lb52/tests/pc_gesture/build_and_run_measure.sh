#!/bin/bash
SRC="D:/VC/MotionBeat/firmware/sf32lb52/src"
TEST="D:/VC/MotionBeat/firmware/sf32lb52/tests/pc_gesture"

gcc -std=c99 -O2 -c "$SRC/gesture_state_machine.c" -I"$SRC" -o "$TEST/gesture_state_machine.o" || exit 1
gcc -std=c99 -O2 -c "$SRC/gesture_rt.c" -I"$SRC" -o "$TEST/gesture_rt.o" || exit 1
gcc -std=c99 -O2 -c "$SRC/gesture_infer.c" -I"$SRC" -o "$TEST/gesture_infer.o" || exit 1
gcc -std=c99 -O2 -c "$SRC/gesture_features.c" -I"$SRC" -o "$TEST/gesture_features.o" || exit 1
gcc -std=c99 -O2 -c "$SRC/gesture_model.c" -I"$SRC" -o "$TEST/gesture_model.o" || exit 1
gcc -std=c99 -O2 -c "$TEST/measure_phase41.c" -I"$SRC" -I"$TEST" -o "$TEST/measure_phase41.o" || exit 1
gcc "$TEST/gesture_state_machine.o" "$TEST/gesture_rt.o" "$TEST/gesture_infer.o" \
    "$TEST/gesture_features.o" "$TEST/gesture_model.o" "$TEST/measure_phase41.o" \
    -lm -o "$TEST/measure_phase41.exe" || exit 1
"$TEST/measure_phase41.exe"
