/* C ABI of the shared core for the PC (ADR-0003): loaded by Python with ctypes (elevsim.corelib).
 * Plain C types only, so the library works with any Python version and compiler. */
#ifndef ELEVCORE_C_H
#define ELEVCORE_C_H

#include <stdint.h>

#if defined(_WIN32)
#define ELEVCORE_API __declspec(dllexport)
#else
#define ELEVCORE_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* Bump when a signature below changes; corelib refuses a mismatching library. */
#define ELEVCORE_ABI_VERSION 4

ELEVCORE_API int32_t elevcore_abi_version(void);

/* sha256 of the core sources this library was built from (64 hex chars). */
ELEVCORE_API const char* elevcore_core_hash(void);

/* A protocol session (the board's static configuration). */
ELEVCORE_API void* elevcore_session_new(void);
ELEVCORE_API void elevcore_session_free(void* session);

/* Handle one protocol message (UTF-8 JSON, no newline). Writes the reply into `reply` and returns
 * its length; if `cap` is too small, returns -(needed length) and writes nothing. */
ELEVCORE_API int32_t elevcore_handle(void* session, const char* msg, int32_t msg_len, char* reply,
                                     int32_t cap);

/* PC-only (not part of the board protocol): typed route planning for the simulator (card C4).
 * A car handle is decoded once from its CarConfig JSON; planning then uses flat int arrays.
 * head = [mode, floor, dir, t_ms, target, aux_ms]; waiting = [src0, dst0, src1, dst1, ...];
 * extra = [src, dst] or NULL. Outputs: stops[8 * k] = floor, arrive, open, depart, alight, board,
 * load_after, dir_after; pax[4 * i] = pickup_ms, drop_ms, pickup_stop, drop_stop for passenger i
 * (onboard first, then waiting, then extra). Returns the number of stops, -1 for bad input,
 * -2 if a buffer is too small. */
ELEVCORE_API void* elevcore_car_new(const char* car_json, int32_t len);
ELEVCORE_API void elevcore_car_free(void* car);
ELEVCORE_API int32_t elevcore_car_plan(void* car, const int64_t* head, const int32_t* waiting,
                                       int32_t n_waiting, const int32_t* onboard, int32_t n_onboard,
                                       int64_t now_ms, const int32_t* extra, int64_t* stops,
                                       int32_t cap_stops, int64_t* pax, int32_t cap_pax);

#ifdef __cplusplus
}
#endif

#endif
