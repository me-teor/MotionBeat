#!/bin/bash
SRC="D:/VC/MotionBeat/firmware/sf32lb52/src"
TEST="D:/VC/MotionBeat/firmware/sf32lb52/tests/pc_gesture"
OUT="$TEST/test_gesture_pc.exe"

echo "Compiling object files..."
gcc -std=c99 -c "$SRC/gesture_model.c" -I"$SRC" -o "$TEST/gesture_model.o" || exit 1
gcc -std=c99 -c "$SRC/gesture_features.c" -I"$SRC" -o "$TEST/gesture_features.o" || exit 1
gcc -std=c99 -c "$SRC/gesture_infer.c" -I"$SRC" -o "$TEST/gesture_infer.o" || exit 1
gcc -std=c99 -c "$TEST/test_gesture_pc.c" -I"$SRC" -I"$TEST" -o "$TEST/test_gesture_pc.o" || exit 1

echo "Linking..."
gcc "$TEST/gesture_model.o" "$TEST/gesture_features.o" "$TEST/gesture_infer.o" "$TEST/test_gesture_pc.o" -lm -o "$OUT" || exit 1

echo "Running tests..."
"$OUT"
