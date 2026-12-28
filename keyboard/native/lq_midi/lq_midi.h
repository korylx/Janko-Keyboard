#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* 0 = ok, nonzero = error. Call lq_midi_last_error() for details. */
int lq_midi_probe(void);
int lq_midi_open(void);
int lq_midi_send_short(uint32_t packed_short_msg);
int lq_midi_close(void);
const wchar_t* lq_midi_device_name(void);
const wchar_t* lq_midi_last_error(void);

#ifdef __cplusplus
}
#endif
