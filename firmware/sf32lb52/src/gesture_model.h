#ifndef MB_GESTURE_MODEL_H
#define MB_GESTURE_MODEL_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define MB_GESTURE_FEATURE_COUNT 65
#define MB_GESTURE_CLASS_COUNT 5
#define MB_GESTURE_TREE_COUNT 20
#define MB_GESTURE_NODE_COUNT 264
typedef struct {
    int16_t feature; /* -1 means leaf */
    int16_t left;
    int16_t right;
    float threshold;
    float probability[MB_GESTURE_CLASS_COUNT];
} mb_gesture_node_t;
extern const mb_gesture_node_t mb_gesture_nodes[MB_GESTURE_NODE_COUNT];
extern const uint16_t mb_gesture_tree_roots[MB_GESTURE_TREE_COUNT];
int mb_gesture_predict_proba(const float features[MB_GESTURE_FEATURE_COUNT],
                             float probabilities[MB_GESTURE_CLASS_COUNT]);
int mb_gesture_predict(const float features[MB_GESTURE_FEATURE_COUNT],
                       float probabilities[MB_GESTURE_CLASS_COUNT]);
const char *mb_gesture_label(int class_id);
#ifdef __cplusplus
}
#endif
#endif
