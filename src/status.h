/*
 * Optional status reporting over USB CDC (APP_USB_STATUS=1, diagnostic
 * builds only, B-20). Once per second a snapshot is taken and emitted as a
 * few short "key=value" lines, one line per main-loop iteration, and only
 * when the CDC buffer has room for the whole line, so nothing waits on USB.
 *
 * The same report is also available as binary records (status_rec.h) for
 * the application to send by other means.
 */
#ifndef STATUS_H
#define STATUS_H

#include <stdbool.h>
#include <stdint.h>

#include "status_rec.h"

void status_init(void);
void status_poll(void);

/* Report number of the latest snapshot: changes once per report period
 * (1 s). 0 until the first snapshot, and always 0 without APP_USB_STATUS. */
uint32_t status_seq(void);

/* Fill a record from the latest snapshot plus live values (status_rec.h).
 * Main loop only (e.g. from app_poll()); each call costs a few
 * microseconds, so fill once per new status_seq() rather than every epoch.
 * Returns false, with the record still filled, before the first snapshot.
 * Without APP_USB_STATUS the record is all zeros and false is returned. */
bool status_fill_full(status_full_t *f);
bool status_fill_compact(status_compact_t *c);

#endif /* STATUS_H */
