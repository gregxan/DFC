/*
 * The USB console report as binary records (diagnostic builds).
 *
 * status.c prints a report every second over USB CDC, either readable or as
 * "GROUP key=value" machine lines ('h' / 'm'). The two records below hold the
 * same data in binary form, so the application can send it some other way
 * (e.g. on a UART link to a host). This file only defines and fills them;
 * how and when they are sent is up to the application.
 *
 *   status_full_t     Everything either console format prints. A host can
 *                     rebuild the readable report and the machine lines
 *                     line for line from it. The only other inputs are the
 *                     firmware's fixed strings and limits, all in status.c,
 *                     indexed by the codes stored here (crash crumb, fault
 *                     cause, IRQ number, CFSR bits, verdict ids, ...).
 *
 *   status_compact_t  Packed, 110 bytes. Keeps what a person needs during a
 *                     debug session to decide that something is wrong and
 *                     where to look. Every ATTENTION item of the readable
 *                     report can be worked out from it (deltas from two
 *                     consecutive records). Fields are as narrow as the
 *                     values allow; counters saturate rather than wrap.
 *                     Nothing is compressed: every field sits at a fixed
 *                     offset in plain binary.
 *
 * Both are filled from the status reporter's latest snapshot. Counters and
 * their per-report changes come from that snapshot, which is taken once per
 * report period (1 s). Live values such as the field, timings and byte
 * totals are read at the fill call, as the console reads them when it
 * formats a line. Fill them from the main loop only (status_fill_full(),
 * status_fill_compact() in status.h). status_seq() changes when a new
 * snapshot exists, so the application can fill and send once per report.
 *
 * Both end in four reserved 32-bit words, always 0, so fields can be added
 * later without moving the others.
 *
 * Byte order: little-endian (RP2350). Neither struct has a pointer, a bool
 * or any implicit padding. Their layout is fixed by the _Static_asserts at
 * the end of this file. Change it only together with STATUS_*_VERSION.
 *
 * This header needs nothing but <stdint.h>, so host tools and tests can use
 * it as it is.
 */
#ifndef STATUS_REC_H
#define STATUS_REC_H

#include <stddef.h>
#include <stdint.h>

/* ===================================================================== */
/* Full record                                                            */
/* ===================================================================== */

#define STATUS_FULL_VERSION 1u

/* Counters: total since boot and the change in the last report period.
 * The readable report shows "total (+delta)"; machine lines show the total. */
typedef struct {
    uint32_t total;
    uint32_t delta;
} status_ctr_t;

/* One UART link: lines L0 / L1, the UART table of the readable report. */
typedef struct {
    status_ctr_t rx_overflow; /* DIAG_Lx_RX_OVERFLOW                        */
    status_ctr_t tx_reject;   /* DIAG_Lx_TX_REJECT                          */
    status_ctr_t framing;     /* DIAG_Lx_FRAMING                            */
    status_ctr_t brk;         /* DIAG_Lx_BREAK                              */
    status_ctr_t overrun;     /* DIAG_Lx_OVERRUN                            */
    status_ctr_t pattern_err; /* test apps (g_app_rx_pattern_errors); 0 in user */
    uint32_t baud;            /* actual baud rate (g_diag_actual_baud)      */
    uint32_t rx_hwm;          /* peak RX ring fill, bytes                   */
    uint32_t tx_hwm;          /* peak TX ring fill, bytes                   */
    uint32_t tx_irq;          /* TX DMA completion interrupts since boot    */
    uint32_t rx_bytes;        /* since boot (wraps at 2^32)                 */
    uint32_t tx_bytes;
    uint32_t rx_period;       /* bytes in the last report period ("kB/s")   */
    uint32_t tx_period;
} status_full_link_t;

/* Saturation values the status report knows by name. */
#define STATUS_PARTITION_NONE (-1)    /* no partition table               */
#define STATUS_PARTITION_UNKNOWN (-9) /* rom_get_boot_info() failed       */

typedef struct {
    uint8_t version;    /* STATUS_FULL_VERSION                              */
    uint8_t app_mode;   /* APP_MODE_ECHO 0, APP_MODE_PATTERN 1, APP_MODE_USER 2 */
    uint16_t size;      /* sizeof(status_full_t)                            */
    uint32_t seq;       /* report number ("status #", STAT seq)             */
    uint32_t uptime_ms; /* time since boot at the fill ("up hh:mm:ss", t_ms) */
    char build_id[16];  /* g_build_id, first 16 characters, NUL-padded      */
    /* Firmware line / STAT. */
    int8_t partition;   /* 0 = slot A, 1 = slot B, STATUS_PARTITION_*       */
    uint8_t boot_type;  /* boot_info_t.boot_type (bit 7: chained boot)      */
    uint8_t tbyb;       /* boot_info_t.tbyb_and_update_info (BUY_PENDING = on trial) */
    uint8_t chip_rev;   /* rp2350_chip_version()                            */
    uint8_t baud_ok;    /* both UARTs within LINK_BAUD_TOLERANCE_PPM        */
    uint8_t trial;      /* boot info read and BUY_PENDING set: on trial     */
    uint8_t pad0[2];
} status_full_hdr_t;

/* Last reset (D-9): crash_t, with the panic message copied out of flash. */
typedef struct {
    uint32_t irq;          /* watchdog: interrupt running (IRQ + 1, 0 = none) */
    uint32_t isr_tick;     /* watchdog: last tick count from the tick ISR    */
    uint32_t loop_tick;    /* watchdog: last tick count seen by the main loop */
    uint32_t pc, lr, cfsr; /* fault                                          */
    uint32_t panic_fmt;    /* panic: address of the message format string    */
    uint32_t panic_arg[2]; /* panic: first two arguments                     */
    uint8_t kind;          /* CRASH_KIND_* (0 none, 1 watchdog, 2 fault, 3 panic) */
    uint8_t crumb;         /* CRUMB_* where the main loop was                */
    uint8_t exception;     /* active exception (>= 16: IRQ = exception - 16) */
    uint8_t panic_msg_ok;  /* panic_msg holds the format text (else "not readable") */
    char panic_msg[100];   /* panic: format text, '\n' -> ' ', NUL-terminated.
                            * Formatted with panic_arg[] unless it contains
                            * "%s" or "%%" (shown as it is).               */
} status_full_crash_t;

/* MAGNETOMETER block, MAG / MAGS / CAL lines. */
typedef struct {
    status_ctr_t i2c_error;
    status_ctr_t missed_tick;
    status_ctr_t timeout;
    status_ctr_t no_ack;
    status_ctr_t wrong_id;
    status_ctr_t bus_clear;
    status_ctr_t recovered;
    status_ctr_t not_ready;
    status_ctr_t offset_cal;
    status_ctr_t saturated;
    status_ctr_t runtime_fault;
    int32_t field[3];       /* x, y, z: 16384 counts/G, offset removed if
                             * offset_apply; 0 when no valid sample       */
    int32_t offset[3];      /* calibrated bridge offset, same counts       */
    uint32_t rate_hz;       /* mag_rate_hz(): in use                       */
    uint32_t rate_req_hz;   /* g_mag_rate_hz: requested                    */
    uint32_t sr_mode;       /* g_mag_sr_mode (MAG_SR_*)                    */
    uint32_t sr_interval;   /* g_mag_sr_interval                           */
    /* Test applications only (0 in user builds). */
    status_ctr_t valid;     /* valid samples; delta per report             */
    status_ctr_t gaps;      /* missing samples; delta per report           */
    uint32_t invalid;
    uint32_t stale;
    uint32_t noise_n;       /* D-10: valid samples in the last period      */
    uint32_t noise_ug[3];   /* D-10: RMS noise x, y, z, micro-gauss        */
    /* Bus stall diagnostic (mag_stuck_t). */
    uint32_t stuck_flags;   /* MAG_STUCK_*                                 */
    uint32_t stuck_ticks;   /* consecutive stuck ticks now (0 = not stuck) */
    uint32_t stuck_max;     /* longest run since boot                      */
    uint32_t stuck_runs;    /* runs longer than 10 ticks                   */
    uint32_t stuck_abrt_src;
    uint32_t stuck_txflr;
    uint32_t stuck_status;
    uint8_t stuck_state;
    uint8_t fault;          /* mag_fault()                                 */
    uint8_t cause;          /* mag_fault_cause_t                           */
    uint8_t fault_id;       /* product ID of the last wrong-ID failure     */
    uint8_t bw;             /* mag_rate_bw(rate_hz): MMC_CTRL1_BW_* (0..3) */
    uint8_t sample_valid;   /* the latest sample is present and valid      */
    uint8_t offset_valid;
    uint8_t offset_apply;
    uint8_t rate_req_supported; /* mag_rate_supported(rate_req_hz)         */
    uint8_t pad0[3];
} status_full_mag_t;

/* "Saved" line (NV-12): nv_stats_t and the stored settings. */
typedef struct {
    uint32_t seq;           /* current record; 0 = nothing saved           */
    uint32_t saves;         /* saves since boot                            */
    uint32_t erases;        /* sector erases since boot                    */
    int32_t last_err;       /* last save: 0 = OK, else NV_ERR_* / flash error */
    uint32_t last_us;       /* last save duration                          */
    uint32_t rate_hz;       /* settings_mag_rate_hz(): 0 = none / default  */
    uint8_t offset_apply;   /* settings_mag_offset_apply()                 */
    uint8_t offset_raw;     /* dfc_settings_t.mag_offset (NV_OFFSET_*)     */
    uint8_t pad0[2];
} status_full_nv_t;

/* Wiring line, WIRE (wirecheck_t). */
typedef struct {
    uint8_t ran;
    uint8_t sda_low, scl_low;       /* held low with the internal pull-up */
    uint8_t sda_pullup, scl_pullup; /* external pull-up seen               */
    uint8_t shorted;                /* SDA-SCL short                       */
    uint8_t mag_found;              /* 0x30 answered as wired              */
    uint8_t mag_found_swapped;      /* 0x30 answered with SDA/SCL swapped  */
    uint8_t n_found[2];             /* addresses that answered: [0] wired, [1] swapped */
    uint8_t found[2][4];            /* the first WIRE_MAX_FOUND of them    */
    uint8_t verdict;                /* wirecheck_verdict_id()              */
    uint8_t pad0;
} status_full_wire_t;

/* Start-up / Meas. time lines, BOOT (mag_boot_t). */
typedef struct {
    uint16_t t_fast_us;     /* 800 Hz; 0 = error, 0xFFFF = never (> 20 ms) */
    uint16_t t_slow_us;     /* 100 Hz                                       */
    uint16_t t_rs_us;       /* 800 Hz before a repeated START               */
    uint16_t t_200_us;      /* 200 Hz                                       */
    uint8_t ran;
    uint8_t id;
    uint8_t status;
    uint8_t cause;
    uint8_t cal_ok;
    uint8_t cal_status;
    uint8_t burst_status;
    uint8_t direct_status;
    uint8_t verdict;        /* STATUS_BOOT_VERDICT_*                        */
    uint8_t pad0[3];
} status_full_boot_t;

/* status.c boot_verdict(), in order. */
enum {
    STATUS_BOOT_VERDICT_NOT_RUN = 0,
    STATUS_BOOT_VERDICT_NEVER_FINISH,
    STATUS_BOOT_VERDICT_800HZ_IGNORED,
    STATUS_BOOT_VERDICT_OTP_CLEAR,
    STATUS_BOOT_VERDICT_OK_STATUS_FIRST,
    STATUS_BOOT_VERDICT_RS_IGNORED,
    STATUS_BOOT_VERDICT_OTP_CLEAR_TIMING_OK,
    STATUS_BOOT_VERDICT_OK,
    STATUS_BOOT_VERDICT_COUNT
};

/* Sections the user application profiles (PROF_COUNT - 1: PROF_APP_MAG,
 * PROF_APP_LINK0, PROF_APP_LINK1). status.c checks the count. */
#define STATUS_PROF_SECTIONS 3u

typedef struct {
    uint32_t last_us, max_us, avg_us;
} status_full_prof_t;

/* TIMING block, TIM_NS / EPOCH / PROF lines and STAT timing fields. */
typedef struct {
    /* Worst case since boot, ns (DIAG_T_*). */
    uint32_t isr_uart0_ns;
    uint32_t isr_uart1_ns;
    uint32_t isr_txdma_ns;
    uint32_t isr_i2c_ns;
    uint32_t isr_tick_ns;
    uint32_t crit_ns;
    uint32_t api_read_ns;
    uint32_t api_write_ns;
    uint32_t api_mag_ns;
    uint32_t loop_max_us;   /* main-loop pass (DIAG_T_LOOP)                */
    uint32_t status_max_us; /* status reporter (DIAG_T_STATUS)             */
    status_ctr_t tick_overrun;
    status_ctr_t epoch_overrun;
    /* User application only (0 in test builds). */
    uint32_t epoch_last_us;
    uint32_t epoch_max_us;
    uint32_t epoch_avg_us;
    uint32_t epoch_start_max_us;
    uint32_t epoch_count;   /* low 32 bits, as the EPOCH line prints it     */
    status_full_prof_t prof[STATUS_PROF_SECTIONS];
} status_full_timing_t;

typedef struct {
    status_full_hdr_t hdr;
    status_full_crash_t crash;
    status_full_link_t link[2];
    status_full_mag_t mag;
    status_full_nv_t nv;
    status_full_wire_t wire;
    status_full_boot_t boot;
    status_full_timing_t timing;
    uint32_t reserved[4]; /* for future fields: sent as 0, ignored by readers */
} status_full_t;

/* ===================================================================== */
/* Compact record                                                         */
/* ===================================================================== */

#define STATUS_COMPACT_VERSION 1u

/* flags */
#define STATUS_C_BAUD_OK 0x01u      /* both UART baud rates in tolerance          */
#define STATUS_C_MAG_FAULT 0x02u    /* magnetometer faulted (cause in mag)        */
#define STATUS_C_SAMPLE_VALID 0x04u /* field[] is from a valid sample             */
#define STATUS_C_TRIAL 0x08u        /* firmware on trial, not confirmed (TBYB)    */
#define STATUS_C_NV_ERR 0x10u       /* last settings save failed                  */
#define STATUS_C_RATE_PENDING 0x20u /* requested mag rate differs from rate in use */

/* sys: app mode, crash kind and breadcrumb */
#define STATUS_C_SYS_APP_MODE(s) ((s) & 0x03u)          /* APP_MODE_*   */
#define STATUS_C_SYS_CRASH_KIND(s) (((s) >> 2) & 0x03u) /* CRASH_KIND_* */
#define STATUS_C_SYS_CRASH_CRUMB(s) (((s) >> 4) & 0x07u) /* CRUMB_*     */

/* boot: firmware slot and boot type */
#define STATUS_C_SLOT_A 0u
#define STATUS_C_SLOT_B 1u
#define STATUS_C_SLOT_NONE 2u    /* no partition table */
#define STATUS_C_SLOT_UNKNOWN 3u /* boot info not read, or another partition */
#define STATUS_C_BOOT_SLOT(b) ((b) & 0x03u)
#define STATUS_C_BOOT_TYPE(b) (((b) >> 2) & 0x07u) /* boot_type & 7: 0 normal, 2 BOOTSEL, 3 RAM image, 4 flash update */

/* mag: fault cause, rate in use, offset state */
#define STATUS_C_MAG_CAUSE(m) ((m) & 0x07u)         /* mag_fault_cause_t */
#define STATUS_C_MAG_RATE_IDX(m) (((m) >> 3) & 0x07u) /* index into STATUS_C_RATES_HZ; 7 = other */
#define STATUS_C_MAG_OFFSET_VALID 0x40u
#define STATUS_C_MAG_OFFSET_APPLY 0x80u
#define STATUS_C_RATES_HZ {1000u, 500u, 250u, 200u, 100u, 50u}
#define STATUS_C_RATE_OTHER 7u

/* wire: start-up wiring check, one bit each */
#define STATUS_C_WIRE_RAN 0x01u
#define STATUS_C_WIRE_SDA_LOW 0x02u
#define STATUS_C_WIRE_SCL_LOW 0x04u
#define STATUS_C_WIRE_SDA_PULLUP 0x08u
#define STATUS_C_WIRE_SCL_PULLUP 0x10u
#define STATUS_C_WIRE_SHORTED 0x20u
#define STATUS_C_WIRE_MAG 0x40u         /* sensor answered at 0x30 as wired   */
#define STATUS_C_WIRE_MAG_SWAPPED 0x80u /* ... only with SDA/SCL swapped      */

/* worst: which handler / API call the *_worst_ns timings belong to */
#define STATUS_C_WORST_ISR(w) ((w) & 0x07u)        /* 0 UART0 err, 1 UART1 err, 2 TX DMA, 3 I2C, 4 tick */
#define STATUS_C_WORST_API(w) (((w) >> 3) & 0x03u) /* 0 link_read, 1 link_write, 2 mag_read_latest */

/* Per UART. Counters are totals since boot, saturating at 0xFFFF. */
typedef struct __attribute__((packed)) {
    uint16_t rx_overflow;
    uint16_t tx_reject;
    uint16_t framing;
    uint16_t brk;
    uint16_t overrun;
    uint16_t pattern_err; /* test apps; 0 in user builds                    */
    uint16_t rx_hwm;      /* peak ring fill, bytes (rings are <= 8 KB)      */
    uint16_t tx_hwm;
    uint16_t rx_rate;     /* last report period, units of 10 bytes (as the  */
    uint16_t tx_rate;     /* console's kB/s with two decimals)              */
} status_compact_link_t;

/* What the compact record leaves out of the full one, as less needed while
 * debugging (all of it is in status_full_t):
 *   - build ID, chip revision, actual baud rates (baud_ok kept), report
 *     format;
 *   - crash LR, CFSR, watchdog tick counts, panic arguments and text (the
 *     message is found in the ELF from crash_addr);
 *   - per-report deltas (difference of two consecutive records), byte
 *     totals, TX interrupt counts;
 *   - offset values, requested rate (pending flag kept), SET/RESET mode,
 *     bandwidth, the offset_cal, saturated and bus_clear counters, valid /
 *     invalid / stale counts and noise (gaps kept), most of the stall
 *     diagnostic (flags and current length kept);
 *   - saved-settings details (failure flag kept);
 *   - wiring addresses found and start-up timing experiment;
 *   - per-handler timings (worst of each group kept), status reporter time,
 *     epoch last / average / start latency / count, per-section profile. */
typedef struct __attribute__((packed)) {
    uint8_t version;   /* STATUS_COMPACT_VERSION                            */
    uint8_t seq;       /* report number, low 8 bits (shows lost records)    */
    uint32_t uptime_s; /* seconds since boot                                */
    uint8_t flags;     /* STATUS_C_* flags                                  */
    uint8_t sys;       /* STATUS_C_SYS_*                                    */
    uint8_t boot;      /* STATUS_C_BOOT_*                                   */
    uint8_t wire;      /* STATUS_C_WIRE_*                                   */
    /* Last reset. */
    uint8_t crash_exc;   /* fault, panic: exception number (>= 16: IRQ + 16);
                          * watchdog: interrupt running (IRQ + 1, 0 = none) */
    uint32_t crash_addr; /* fault: PC; panic: message format address; else 0 */
    /* Magnetometer. */
    uint8_t mag;          /* STATUS_C_MAG_*                                 */
    uint8_t mag_fault_id; /* product ID read in the last wrong-ID failure   */
    int16_t field[3];     /* x, y, z at 4096 counts/G (as mag_field16())    */
    uint16_t i2c_error;   /* totals, saturating at 0xFFFF                   */
    uint16_t timeout;
    uint16_t missed_tick;
    uint16_t not_ready;
    uint16_t runtime_fault;
    uint16_t probe_fail;  /* no answer + wrong ID                           */
    uint16_t gaps;        /* test apps: missing samples; 0 in user builds   */
    uint8_t recovered;    /* saturating at 0xFF                             */
    uint8_t stuck_ticks;  /* bus stalled for this many ticks now (sat. 0xFF) */
    uint16_t stuck_flags; /* MAG_STUCK_* at the latest stall                */
    /* UARTs. */
    status_compact_link_t link[2];
    /* Timing, worst case since boot (saturating at 0xFFFF). */
    uint8_t worst;              /* STATUS_C_WORST_*                         */
    uint16_t isr_worst_ns;      /* slowest interrupt handler                */
    uint16_t crit_ns;           /* longest critical section                 */
    uint16_t api_worst_ns;      /* slowest API call                         */
    uint16_t loop_max_us;       /* user: epoch work; test apps: loop pass   */
    uint16_t tick_overrun;      /* totals                                   */
    uint16_t epoch_overrun;
    uint32_t reserved[4];       /* for future fields: sent as 0, ignored by readers */
} status_compact_t;

/* Compact record from a full one (pure: no hardware access, usable on a
 * host). status_fill_compact() is status_fill_full() followed by this. */
void status_compact_from_full(const status_full_t *f, status_compact_t *c);

/* ---- layout checks --------------------------------------------------- */

_Static_assert(sizeof(status_ctr_t) == 8u, "status_ctr_t layout");
_Static_assert(sizeof(status_full_hdr_t) == 36u, "status_full_hdr_t layout");
_Static_assert(sizeof(status_full_crash_t) == 140u, "status_full_crash_t layout");
_Static_assert(sizeof(status_full_link_t) == 80u, "status_full_link_t layout");
_Static_assert(sizeof(status_full_mag_t) == 208u, "status_full_mag_t layout");
_Static_assert(sizeof(status_full_nv_t) == 28u, "status_full_nv_t layout");
_Static_assert(sizeof(status_full_wire_t) == 20u, "status_full_wire_t layout");
_Static_assert(sizeof(status_full_boot_t) == 20u, "status_full_boot_t layout");
_Static_assert(sizeof(status_full_timing_t) == 116u, "status_full_timing_t layout");
_Static_assert(sizeof(status_full_t) == 744u, "status_full_t layout");
_Static_assert(sizeof(status_compact_link_t) == 20u, "status_compact_link_t layout");
_Static_assert(sizeof(status_compact_t) == 110u, "status_compact_t layout");
_Static_assert(offsetof(status_compact_t, link) == 41u, "status_compact_t layout");
_Static_assert(offsetof(status_compact_t, reserved) == 94u, "status_compact_t layout");
_Static_assert(offsetof(status_full_t, reserved) == 728u, "status_full_t layout");

#endif /* STATUS_REC_H */
