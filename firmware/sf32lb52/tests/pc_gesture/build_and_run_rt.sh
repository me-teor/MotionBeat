#!/bin/bash
SRC="D:/VC/MotionBeat/firmware/sf32lb52/src"
TEST="D:/VC/MotionBeat/firmware/sf32lb52/tests/pc_gesture"

echo "Compiling..."
gcc -std=c99 -O2 -c "$SRC/gesture_model.c"   -I"$SRC" -o "$TEST/gesture_model.o"   || exit 1
gcc -std=c99 -O2 -c "$SRC/gesture_features.c" -I"$SRC" -o "$TEST/gesture_features.o" || exit 1
gcc -std=c99 -O2 -c "$SRC/gesture_infer.c"   -I"$SRC" -o "$TEST/gesture_infer.o"   || exit 1
gcc -std=c99 -O2 -c "$SRC/gesture_rt.c"      -I"$SRC" -o "$TEST/gesture_rt.o"      || exit 1
gcc -std=c99 -O2 -c "$TEST/test_gesture_rt.c" -I"$SRC" -I"$TEST" -o "$TEST/test_gesture_rt.o" || exit 1

echo "Linking..."
gcc "$TEST/gesture_model.o" "$TEST/gesture_features.o" "$TEST/gesture_infer.o" \
    "$TEST/gesture_rt.o" "$TEST/test_gesture_rt.o" -lm -o "$TEST/test_gesture_rt.exe" || exit 1

echo "Running..."
"$TEST/test_gesture_rt.exe"
