#include <stdio.h>
#include "gesture_state_machine.h"
#include "gesture_rt.h"

int main(void)
{
    printf("=== Phase 4.1 Resource Measurement ===\n\n");

    printf("mb_gesture_sm_config_t:  %zu bytes\n", sizeof(mb_gesture_sm_config_t));
    printf("mb_gesture_event_t:      %zu bytes\n", sizeof(mb_gesture_event_t));
    printf("mb_gesture_sm_diag_t:    %zu bytes\n", sizeof(mb_gesture_sm_diag_t));
    printf("mb_gesture_sm_ctx_t:     %zu bytes\n", sizeof(mb_gesture_sm_ctx_t));
    printf("mb_gesture_sm_state_t:   %zu bytes\n", sizeof(mb_gesture_sm_state_t));

    printf("\nEvent queue:\n");
    printf("  capacity:              %u\n", (unsigned)MB_GESTURE_SM_EVENT_QUEUE_SIZE);
    printf("  per-event size:        %zu bytes\n", sizeof(mb_gesture_event_t));
    printf("  queue total:           %zu bytes\n",
           sizeof(mb_gesture_event_t) * MB_GESTURE_SM_EVENT_QUEUE_SIZE);

    printf("\nmb_gesture_rt_ctx_t:     %zu bytes\n", sizeof(mb_gesture_rt_ctx_t));
    printf("mb_gesture_rt_diag_t:    %zu bytes\n", sizeof(mb_gesture_rt_diag_t));

    printf("\nDiag new fields:\n");
    mb_gesture_sm_diag_t d;
    printf("  queue_overflows offset: %zu\n",
           (size_t)((char *)&d.queue_overflows - (char *)&d));
    printf("  blocked_directions offset: %zu\n",
           (size_t)((char *)&d.blocked_directions - (char *)&d));

    return 0;
}
