#!/bin/bash
TEST="D:/VC/MotionBeat/firmware/sf32lb52/tests/pc_gesture"

rm -f "$TEST/test_concurrency.o" "$TEST/test_concurrency.exe"

echo "Compiling test_concurrency.c..."
gcc -std=c99 -O2 -c "$TEST/test_concurrency.c" -o "$TEST/test_concurrency.o" -pthread
if [ $? -ne 0 ]; then echo "FAIL: compile"; exit 1; fi

echo "Linking..."
gcc "$TEST/test_concurrency.o" -lpthread -o "$TEST/test_concurrency.exe"
if [ $? -ne 0 ]; then echo "FAIL: link"; exit 1; fi

echo "Running..."
"$TEST/test_concurrency.exe"
