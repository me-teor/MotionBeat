#!/bin/bash
SRC="D:/VC/MotionBeat/firmware/sf32lb52/src"
TEST="D:/VC/MotionBeat/firmware/sf32lb52/tests/pc_gesture"

rm -f "$TEST/gesture_state_machine.o" "$TEST/test_action_event.o" "$TEST/test_action_event.exe"

echo "Compiling gesture_state_machine.c..."
gcc -std=c99 -O2 -c "$SRC/gesture_state_machine.c" -I"$SRC" -o "$TEST/gesture_state_machine.o"
if [ $? -ne 0 ]; then echo "FAIL: compile sm"; exit 1; fi

echo "Compiling test_action_event.c..."
gcc -std=c99 -O2 -c "$TEST/test_action_event.c" -I"$SRC" -I"$TEST" -o "$TEST/test_action_event.o"
if [ $? -ne 0 ]; then echo "FAIL: compile test"; exit 1; fi

echo "Linking..."
gcc "$TEST/gesture_state_machine.o" "$TEST/test_action_event.o" -lm -o "$TEST/test_action_event.exe"
if [ $? -ne 0 ]; then echo "FAIL: link"; exit 1; fi

echo "Running..."
"$TEST/test_action_event.exe"
