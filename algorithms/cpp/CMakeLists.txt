cmake_minimum_required(VERSION 3.16)
project(MotionBeatAlgorithms LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(motionbeat_algorithms STATIC
    src/preprocessing.cpp
    src/imu_stream.cpp
    src/segmentation.cpp
    src/motion_features.cpp
    src/gesture_classifier.cpp
    src/rhythm_judge.cpp
    src/motion_pipeline.cpp
    src/csv_loader.cpp
    src/annotation.cpp
    src/replay_session.cpp
    src/evaluator.cpp
    src/calibration.cpp
    src/coordinate_config_loader.cpp
)

target_include_directories(motionbeat_algorithms
    PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include
)

enable_testing()

add_executable(motionbeat_algorithm_tests
    tests/test_main.cpp
)

target_link_libraries(motionbeat_algorithm_tests
    PRIVATE motionbeat_algorithms
)

add_test(
    NAME motionbeat_algorithm_tests
    COMMAND motionbeat_algorithm_tests
)

add_executable(motionbeat_imu_stream_tests
    tests/test_imu_stream.cpp
)
target_link_libraries(motionbeat_imu_stream_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_imu_stream_tests
    COMMAND motionbeat_imu_stream_tests
)

add_executable(motionbeat_segmentation_tests
    tests/test_segmentation.cpp
)
target_link_libraries(motionbeat_segmentation_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_segmentation_tests
    COMMAND motionbeat_segmentation_tests
)

add_executable(motionbeat_gesture_classifier_tests
    tests/test_gesture_classifier.cpp
)
target_link_libraries(motionbeat_gesture_classifier_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_gesture_classifier_tests
    COMMAND motionbeat_gesture_classifier_tests
)

add_executable(motionbeat_rhythm_judge_tests
    tests/test_rhythm_judge.cpp
)
target_link_libraries(motionbeat_rhythm_judge_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_rhythm_judge_tests
    COMMAND motionbeat_rhythm_judge_tests
)

add_executable(motionbeat_pipeline_tests
    tests/test_motion_pipeline.cpp
)
target_link_libraries(motionbeat_pipeline_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_pipeline_tests
    COMMAND motionbeat_pipeline_tests
)

add_executable(motionbeat_csv_loader_tests
    tests/test_csv_loader.cpp
)
target_link_libraries(motionbeat_csv_loader_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_csv_loader_tests
    COMMAND motionbeat_csv_loader_tests
)

add_executable(motionbeat_evaluator_tests
    tests/test_evaluator.cpp
)
target_link_libraries(motionbeat_evaluator_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_evaluator_tests
    COMMAND motionbeat_evaluator_tests
)

add_executable(motionbeat_replay_session_tests
    tests/test_replay_session.cpp
)
target_link_libraries(motionbeat_replay_session_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_replay_session_tests
    COMMAND motionbeat_replay_session_tests
)

add_executable(replay_tool
    src/replay_tool.cpp
)
target_link_libraries(replay_tool
    PRIVATE motionbeat_algorithms
)

add_executable(gesture_service
    src/gesture_service.cpp
)
target_link_libraries(gesture_service
    PRIVATE motionbeat_algorithms
)

add_executable(motionbeat_coordinate_config_tests
    tests/test_coordinate_config_loader.cpp
)
target_link_libraries(motionbeat_coordinate_config_tests
    PRIVATE motionbeat_algorithms
)
add_test(
    NAME motionbeat_coordinate_config_tests
    COMMAND motionbeat_coordinate_config_tests
)
