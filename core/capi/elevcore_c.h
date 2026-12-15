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
#define ELEVCORE_ABI_VERSION 2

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

/* v0 routing (card C1/C2): next floor for a car, or ELEVCORE_NO_STOP. */
#define ELEVCORE_NO_STOP (-1000000)
ELEVCORE_API int32_t elevcore_next_stop_fifo(const int32_t* onboard, int32_t n_onboard,
                                             const int32_t* waiting_src, int32_t n_waiting);

/* PC-only (not part of the board protocol): plan one car's remaining stops (card C3).
 * In:  {"car": CarConfig, "snap": [8 fields], "now_ms": int, "extra": [src, dst] | null}
 * Out: {"status": "ok" | <error>, "stops": [[floor, arrive, open, depart, alight, board,
 *       load_after, dir_after]...], "pickup_ms": [...], "drop_ms": [...], "pickup_stop": [...],
 *       "drop_stop": [...]}. Returns the length, or -(needed length) if cap is too small. */
ELEVCORE_API int32_t elevcore_plan_json(const char* msg, int32_t msg_len, char* reply, int32_t cap);

#ifdef __cplusplus
}
#endif

#endif
