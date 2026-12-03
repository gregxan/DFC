/*
 * Compact status record from the full one (status_rec.h). Pure C, no
 * hardware access: it also builds on a host, for tests and decoders.
 */
#include "status_rec.h"

#include <string.h>

static uint16_t sat16(uint32_t v) {
    return v > 0xFFFFu ? (uint16_t)0xFFFFu : (uint16_t)v;
}

static uint8_t sat8(uint32_t v) {
    return v > 0xFFu ? (uint8_t)0xFFu : (uint8_t)v;
}

/* As mag_field16(): 16384 -> 4096 counts/G, rounded to nearest (halves away
 * from zero), clamped to the int16 range. */
static int16_t field16(int32_t v) {
    int32_t q = v >= 0 ? (v + 2) / 4 : -((-v + 2) / 4);
    if (q > INT16_MAX) {
        q = INT16_MAX;
    } else if (q < INT16_MIN) {
        q = INT16_MIN;
    }
    return (int16_t)q;
}

static uint8_t rate_index(uint32_t hz) {
    static const uint32_t k[] = STATUS_C_RATES_HZ;
    for (unsigned i = 0; i < sizeof k / sizeof k[0]; i++) {
        if (k[i] == hz) {
            return (uint8_t)i;
        }
    }
    return (uint8_t)STATUS_C_RATE_OTHER;
}

/* Index of the largest of n values (the first, on a tie: as status.c). */
static unsigned worst(const uint32_t *v, unsigned n) {
    unsigned w = 0;
    for (unsigned i = 1; i < n; i++) {
        if (v[i] > v[w]) {
            w = i;
        }
    }
    return w;
}

void status_compact_from_full(const status_full_t *f, status_compact_t *c) {
    memset(c, 0, sizeof *c);
    c->version = (uint8_t)STATUS_COMPACT_VERSION;
    c->seq = (uint8_t)f->hdr.seq;
    c->uptime_s = f->hdr.uptime_ms / 1000u;

    /* Flags. */
    uint8_t fl = 0;
    if (f->hdr.baud_ok) {
        fl |= STATUS_C_BAUD_OK;
    }
    if (f->mag.fault) {
        fl |= STATUS_C_MAG_FAULT;
    }
    if (f->mag.sample_valid) {
        fl |= STATUS_C_SAMPLE_VALID;
    }
    if (f->hdr.trial) {
        fl |= STATUS_C_TRIAL;
    }
    if (f->nv.last_err != 0) {
        fl |= STATUS_C_NV_ERR;
    }
    if (f->mag.rate_req_hz != f->mag.rate_hz) {
        fl |= STATUS_C_RATE_PENDING;
    }
    c->flags = fl;

    c->sys = (uint8_t)((f->hdr.app_mode & 0x03u) | ((f->crash.kind & 0x03u) << 2) | ((f->crash.crumb & 0x07u) << 4));

    unsigned slot;
    switch (f->hdr.partition) {
    case 0:
        slot = STATUS_C_SLOT_A;
        break;
    case 1:
        slot = STATUS_C_SLOT_B;
        break;
    case STATUS_PARTITION_NONE:
        slot = STATUS_C_SLOT_NONE;
        break;
    default:
        slot = STATUS_C_SLOT_UNKNOWN;
        break;
    }
    c->boot = (uint8_t)(slot | ((f->hdr.boot_type & 0x07u) << 2));

    const status_full_wire_t *w = &f->wire;
    c->wire = (uint8_t)((w->ran ? STATUS_C_WIRE_RAN : 0u) | (w->sda_low ? STATUS_C_WIRE_SDA_LOW : 0u) |
                        (w->scl_low ? STATUS_C_WIRE_SCL_LOW : 0u) | (w->sda_pullup ? STATUS_C_WIRE_SDA_PULLUP : 0u) |
                        (w->scl_pullup ? STATUS_C_WIRE_SCL_PULLUP : 0u) | (w->shorted ? STATUS_C_WIRE_SHORTED : 0u) |
                        (w->mag_found ? STATUS_C_WIRE_MAG : 0u) |
                        (w->mag_found_swapped ? STATUS_C_WIRE_MAG_SWAPPED : 0u));

    /* Last reset. */
    switch (f->crash.kind) {
    case 1u: /* CRASH_KIND_WATCHDOG */
        c->crash_exc = sat8(f->crash.irq);
        break;
    case 2u: /* CRASH_KIND_FAULT */
        c->crash_exc = f->crash.exception;
        c->crash_addr = f->crash.pc;
        break;
    case 3u: /* CRASH_KIND_PANIC */
        c->crash_exc = f->crash.exception;
        c->crash_addr = f->crash.panic_fmt;
        break;
    default:
        break;
    }

    /* Magnetometer. */
    const status_full_mag_t *m = &f->mag;
    c->mag = (uint8_t)((m->cause & 0x07u) | (rate_index(m->rate_hz) << 3) |
                       (m->offset_valid ? STATUS_C_MAG_OFFSET_VALID : 0u) |
                       (m->offset_apply ? STATUS_C_MAG_OFFSET_APPLY : 0u));
    c->mag_fault_id = m->fault_id;
    for (unsigned i = 0; i < 3u; i++) {
        c->field[i] = field16(m->field[i]);
    }
    c->i2c_error = sat16(m->i2c_error.total);
    c->timeout = sat16(m->timeout.total);
    c->missed_tick = sat16(m->missed_tick.total);
    c->not_ready = sat16(m->not_ready.total);
    c->runtime_fault = sat16(m->runtime_fault.total);
    uint32_t probe = m->no_ack.total + m->wrong_id.total;
    c->probe_fail = sat16(probe < m->no_ack.total ? 0xFFFFFFFFu : probe);
    c->gaps = sat16(m->gaps.total);
    c->recovered = sat8(m->recovered.total);
    c->stuck_ticks = sat8(m->stuck_ticks);
    c->stuck_flags = sat16(m->stuck_flags);

    /* UARTs. */
    for (unsigned k = 0; k < 2u; k++) {
        const status_full_link_t *l = &f->link[k];
        status_compact_link_t *o = &c->link[k];
        o->rx_overflow = sat16(l->rx_overflow.total);
        o->tx_reject = sat16(l->tx_reject.total);
        o->framing = sat16(l->framing.total);
        o->brk = sat16(l->brk.total);
        o->overrun = sat16(l->overrun.total);
        o->pattern_err = sat16(l->pattern_err.total);
        o->rx_hwm = sat16(l->rx_hwm);
        o->tx_hwm = sat16(l->tx_hwm);
        o->rx_rate = sat16(l->rx_period / 10u);
        o->tx_rate = sat16(l->tx_period / 10u);
    }

    /* Timing. */
    const status_full_timing_t *t = &f->timing;
    const uint32_t isr[5] = {t->isr_uart0_ns, t->isr_uart1_ns, t->isr_txdma_ns, t->isr_i2c_ns, t->isr_tick_ns};
    const uint32_t api[3] = {t->api_read_ns, t->api_write_ns, t->api_mag_ns};
    unsigned wi = worst(isr, 5u), wa = worst(api, 3u);
    c->worst = (uint8_t)(wi | (wa << 3));
    c->isr_worst_ns = sat16(isr[wi]);
    c->crit_ns = sat16(t->crit_ns);
    c->api_worst_ns = sat16(api[wa]);
    c->loop_max_us = sat16(f->hdr.app_mode == 2u ? t->epoch_max_us : t->loop_max_us); /* APP_MODE_USER */
    c->tick_overrun = sat16(t->tick_overrun.total);
    c->epoch_overrun = sat16(t->epoch_overrun.total);
}
