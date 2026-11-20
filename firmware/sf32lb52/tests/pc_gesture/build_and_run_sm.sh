#!/bin/bash
SRC="D:/VC/MotionBeat/firmware/sf32lb52/src"
TEST="D:/VC/MotionBeat/firmware/sf32lb52/tests/pc_gesture"

echo "Compiling..."
gcc -std=c99 -O2 -c "$SRC/gesture_state_machine.c" -I"$SRC" -o "$TEST/gesture_state_machine.o" || exit 1
gcc -std=c99 -O2 -c "$TEST/test_gesture_state_machine.c" -I"$SRC" -I"$TEST" -o "$TEST/test_gesture_state_machine.o" || exit 1

echo "Linking..."
gcc "$TEST/gesture_state_machine.o" "$TEST/test_gesture_state_machine.o" -lm -o "$TEST/test_gesture_state_machine.exe" || exit 1

echo "Running..."
"$TEST/test_gesture_state_machine.exe"
