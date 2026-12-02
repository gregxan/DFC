# XIAO RP2350 — dual UART + MMC5983MA firmware

Bare-metal firmware for the Seeed XIAO RP2350 that implements
*"XIAO RP2350 Firmware Requirements: Dual UART + MMC5983MA"*, Revision 2.26
([docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)):

- **UART0 and UART1 at 921,600 baud.** RX goes by DMA in endless mode, with no
  interrupt in the data path. TX is DMA-driven from a ring buffer.
- **MMC5983MA at 1 kHz on I2C1**, run entirely by DMA and published through a
  double buffer. For lower noise or load it can run at 500, 250, 200, 100 or 50 Hz, using the
  sensor's own slower bandwidth settings with no averaging in firmware (M-3b).
- **A single non-blocking main loop on core 0.** Core 1 stays idle.
- **Builds on Windows** with CMake presets and Ninja. It needs no WSL, MSYS2,
  bash or make.

| Document | Contents |
|---|---|
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | The requirements specification (Rev 2.26), the baseline for this firmware |
| [docs/DESIGN.md](docs/DESIGN.md) | Architecture, interrupt map, requirement traceability, deviations |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | Wiring and procedures for V-1 … V-7, including a board-only loopback self-test |

## Repository layout

```
CMakeLists.txt          build definition (B-6 … B-24)
CMakePresets.json       release / diag / diag-pattern / debug presets (B-7)
partition_table.json    A/B firmware slots; built into pt.uf2 (Rev 2.25)
cmake/host_tools.cmake  finds the toolchain, picotool and pioasm (B-2, B-4)
lib/pico-sdk/           Pico SDK 2.2.0, git submodule (B-9)
src/link.[ch]           UART links: RX DMA ring, TX DMA queue, line errors
src/mag.[ch]            MMC5983MA: DMA transactions, double buffer, aborts
src/tick.[ch]           1 kHz hardware-timer tick
src/diag.[ch]           counters, high-water marks, timing instrumentation
src/status.[ch]         optional USB CDC status lines (diag builds only)
src/main.c              init and the main loop (1 ms epochs for the user app)
src/app.h               application interface: app_init(), app_poll()
src/app_user.c          YOUR APPLICATION (production): 1 ms epoch handlers
src/app_test.c          test application: echo or counting pattern
src/prof.[ch]           section profiling (PROF_BEGIN / PROF_END)
src/updater.[ch]        firmware updater over UART / USB, A/B slots (section 6a)
src/nvstore.[ch]        non-volatile settings in flash (section 6b, Rev 2.28)
src/crash.[ch]          watchdog and crash capture (diag builds, D-9)
src/wirecheck.[ch]      start-up I2C wiring check
src/config.h            compile-time parameters and defaults
src/i2c_bus_clear.pio   PIO program: 9 SCL clocks after a bus fault (M-18)
tools/dfc_update.py     firmware update host tool (USB or UART)
tools/sim_board.py      board simulator for the update tool (Linux)
tools/*.py              other Windows test scripts (V-1 … V-4)
.vscode/                launch.json (SWD debug), tasks.json, settings
```

## Wiring

| Function | XIAO pad | GPIO |
|---|---|---|
| UART0 TX / RX | D6 / D7 | 0 / 1 |
| UART1 TX / RX | D12 / D11 (back pads) | 20 / 21 |
| I2C1 SDA / SCL → MMC5983MA (3.3 V, addr 0x30) | D4 / D5 | 6 / 7 |
| Test pins (diag builds only): UART0 RX_SEEN / TX_WRITE | D8 / D9 | 2 / 4 |
| Test pins (diag builds only): UART1 RX_SEEN / TX_WRITE | D10 / D3 | 3 / 5 |

Fit pull-ups to 3.3 V on SDA and SCL if the breakout has none: 4.7 kΩ at
most, 2.7 kΩ recommended. Check that the rise time is ≤ 300 ns (HW-4).
The MMC5983MA also needs the following (HW-5a); most breakouts provide
them, but check the schematic:
- SPI_CS tied to VDDIO;
- a 10 µF low-ESR capacitor on CAP;
- 1 µF on VDD.

Leave MMC5983MA INT unconnected.

The test pins sit on the SPI0 pads, so all three analog inputs (D0–D2) stay
free. They're driven only in the `diag` and `diag-pattern` builds
(`APP_TEST_PINS`). Before moving any pin, read the pin-selection notes at
the top of `src/config.h`. They list the alternative pads for each UART and
I2C, the pins the board itself uses, and the rules.

Flash is set to the board's actual 2 MB. The SDK board file defaults to
4 MB, which `CMakeLists.txt` overrides (B-11a). The UARTs have no flow control, and both RX pins
have their internal pull-ups enabled.

## Setup on Windows (reference: VS Code extension)

1. Install **Git for Windows**, **Python 3.12** and **VS Code**.
2. Turn on long paths and clone into a short path with no spaces (B-12, B-13):
   ```bash
   git config --global core.longpaths true
   ```
   ```bash
   git clone --recurse-submodules <repo-url> C:\dfc
   ```
   If you already cloned without submodules:
   ```bash
   git submodule update --init --recursive
   ```
3. **Install the toolchain and tools with the Raspberry Pi Pico extension.**
   The extension only downloads tools when it creates or imports a project,
   so let it create a throwaway project once:
   1. In VS Code, install the **Raspberry Pi Pico** extension
      (`raspberry-pi.raspberry-pi-pico`) and the **CMake Tools** extension.
   2. Open the Raspberry Pi Pico view (its icon in the left Activity Bar)
      and choose **New C/C++ Project**.
   3. Fill it in like this:
      - Name: anything, e.g. `pico-tools-bootstrap`.
      - Board: **Seeed XIAO RP2350**, or Pico 2 if it isn't listed.
      - Location: a scratch folder such as `C:\scratch` (not this
        repo).
      - SDK version: **2.2.0**.
      - Under advanced options, if shown: toolchain **14.2.Rel1** and
        picotool **2.2.0**.
   4. Click **Create** and wait until the downloads finish. This takes a few
      minutes the first time.
   5. Check that `%USERPROFILE%\.pico-sdk` now contains `sdk`, `toolchain`,
      `picotool`, `tools`, `openocd`, `cmake` and `ninja` folders.
   6. Close and delete the throwaway project. The tools stay installed.
   7. Put the extension's **CMake** and **Ninja** on `PATH`. The extension
      only uses them inside its own projects. List their folders in
      PowerShell:
      ```bash
      Get-ChildItem $env:USERPROFILE\.pico-sdk\cmake, $env:USERPROFILE\.pico-sdk\ninja
      ```
      Add the folders that **contain the `.exe` files**, not their parent
      `cmake` and `ninja` folders. For example:
      - `C:\Users\<you>\.pico-sdk\cmake\v3.31.5\bin` (contains `cmake.exe`)
      - `C:\Users\<you>\.pico-sdk\ninja\v1.12.1` (contains `ninja.exe`;
        there is no `bin` subfolder)

      Use the version folder names the listing showed. To add them: Start →
      "Edit environment variables for your account" → `Path` → Edit → New.
      Then open a **new** terminal (existing ones keep the old `PATH`),
      fully restart VS Code, and check:
      ```bash
      cmake --version
      ```
      ```bash
      ninja --version
      ```
      If you already have CMake ≥ 3.21 and Ninja installed, skip this step.

   This project doesn't use the SDK copy the extension downloads: it builds
   against its own pinned submodule in `lib/pico-sdk`. It needs the
   extension's **toolchain and host tools**, which `cmake/host_tools.cmake`
   finds under `%USERPROFILE%\.pico-sdk` automatically.

   **Don't** use the extension's *Import Project* on this repository. Import
   rewrites `CMakeLists.txt` and `.vscode/` with the extension's own settings,
   which would replace this project's presets, launch configuration and
   tool discovery. If VS Code offers to import or configure the folder for
   the Pico extension, decline.

   Menu names vary slightly between extension versions. If anything differs,
   the goal is simply to end up with the tools in
   `%USERPROFILE%\.pico-sdk`.
4. **Open this repository's folder** in VS Code: *File → Open Folder…* and
   choose the folder that contains `CMakeLists.txt` and `CMakePresets.json`
   (e.g. `C:\dfc`).
5. **Trust the folder.** When VS Code asks *"Do you trust the authors of the
   files in this folder?"*, choose **Yes, I trust the authors**. In
   *Restricted Mode* (shown in the title bar) the CMake Tools and Pico
   extensions are disabled, and none of the commands below exist. If you
   dismissed the prompt, use *Manage → Trust* from the Restricted Mode
   banner, or run **Workspaces: Manage Workspace Trust** from the Command
   Palette.
6. **Select the preset and build.** CMake Tools reads `CMakePresets.json`.
   Use either route:
   - **Command Palette** (**Ctrl+Shift+P**): run **CMake: Select Configure
     Preset** and pick **Release (production)**. Then run **CMake: Build**,
     or press **F7**.
   - **CMake side panel:** click the **CMake** icon (a triangle) in the left
     Activity Bar. Under **Project Status → Configure**, click the preset
     line ("No configure preset selected") and pick **Release
     (production)**. Then click the **Build** button in the same panel.

   Recent CMake Tools versions show these controls in the side panel rather
   than the status bar. The first configure takes a minute or two. The
   output is `build\release\firmware.uf2`.

   If the CMake commands don't appear:
   - check that **CMake Tools** (`ms-vscode.cmake-tools`) is installed and
     enabled;
   - check that the folder is trusted;
   - check that you opened the top folder (the one with `CMakeLists.txt`).

### Command line (PowerShell or cmd)

The same commands work in either shell and in VS Code (B-7):

```bash
cmake --preset release
```
```bash
cmake --build --preset release
```

The output is `build\release\firmware.uf2` (and `.elf`, `.bin`, `.dis`). The
presets are:

| Preset | Purpose |
|---|---|
| `release` | **Production:** your application (`app_user.c`), `-O3 -g`, no USB |
| `release-echo` | Release-optimised echo test application with test pins (timing read over SWD) |
| `diag` | USB status lines, echo test application (V-1, V-2, V-3, V-5, V-6) |
| `diag-pattern` | USB status, counting-pattern test application (V-1, V-4, loopback self-test) |
| `diag-user` | USB status, **your application**: epoch timing and section profiles on the status lines, D8 high during each epoch |
| `debug` | `CMAKE_BUILD_TYPE=Debug`, your application, only for stepping. Don't use it for timing. |

## Manual setup (tools installed individually)

Install these versions. They match what the VS Code extension installs for
SDK 2.2.0 (B-3, B-10):

| Tool | Version | Notes |
|---|---|---|
| Pico SDK | **2.2.0** (submodule, commit `a1438dff1d38bd9c65dbd693f0e5db4b9ae91779`) | already pinned in `lib/pico-sdk` |
| Arm GNU Toolchain | **14.2.Rel1**, Windows-hosted, `arm-none-eabi` | developer.arm.com |
| CMake | **3.31.6** (≥ 3.21 required) | |
| Ninja | **1.12.1** | |
| picotool | **2.2.0**, prebuilt Windows binary | github.com/raspberrypi/pico-sdk-tools / picotool releases |
| pioasm | **2.2.0**, prebuilt Windows binary | github.com/raspberrypi/pico-sdk-tools releases |
| OpenOCD | **0.12.0+dev**, Raspberry Pi fork, prebuilt | github.com/raspberrypi/pico-sdk-tools releases |
| Python | **3.12.x**, plus `pip install -r tools/requirements.txt` (pyserial 3.5) | |
| Git for Windows | **2.47** or later | |

Put `cmake`, `ninja` and the toolchain's `bin` directory on `PATH`. Then point
the build at the prebuilt host tools, so no MSVC or MinGW host compiler is
needed (B-4). Either set environment variables:

```bash
setx PICO_TOOLCHAIN_PATH C:\tools\arm-gnu-toolchain-14.2.rel1
```
```bash
setx picotool_DIR C:\tools\picotool-2.2.0\picotool
```
```bash
setx pioasm_DIR C:\tools\pico-sdk-tools-2.2.0\pioasm
```

…or put the same three as `cacheVariables` in a `CMakeUserPresets.json`
(git-ignored) that inherits from `release`. Each `*_DIR` is the directory
that contains `picotoolConfig.cmake` / `pioasmConfig.cmake`.

## Flashing

**Day to day, flash new builds with the updater** (diag builds, over USB):
`py tools\dfc_update.py COM13 --enter flash build\diag\firmware.uf2`. The
running firmware's updater writes the build, and the new build's updater
confirms it (see "Firmware updater" below). Use the BOOTSEL drive only for
first-time setup, or to recover a board whose firmware has no working
updater.

### First-time setup: A/B partition table (Rev 2.25, once per board)

The flash holds two firmware slots, A and B, so a field update can write
one while the other keeps running (and fall back if the new image fails).
The layout is in `partition_table.json`: a table at 0 K, slot A at 8 K, slot B
at 1020 K, 1012 KB each, and 16 KB left unpartitioned at the end. That
16 KB holds the saved settings (8 KB at 0x1FC000, section 6b), 4 KB spare,
and the last sector, used by the RP2350-E10 workaround. Updates, copying
`firmware.uf2` and copying `pt.uf2` never touch the settings. Erasing the
whole chip (`picotool erase`) clears them, and the board then starts with
the defaults. Every build
writes `pt.uf2` next to `firmware.uf2`.

1. Hold **B**, tap **R**, release **B**. Copy `pt.uf2` to the `RP2350` drive.
   The table replaces the start of flash, so the old firmware no longer
   boots. The board comes back as the `RP2350` drive.
2. Copy `firmware.uf2` to the drive. On a blank pair it goes into slot B (the
   bootrom fills B first).
3. The diag report's **Firmware** line shows the slot: `slot B (flash update
   boot)` right after a copy, `slot B (normal boot)` after a reset. Without
   the table it says `no partition table`.

After that, flash as below. Each `firmware.uf2` copied to the drive goes into
the slot that is not running and boots from there. The new image stays
selected: after a copy into B the bootrom erases the start of A, and a copy
into A wins over B anyway, so B keeps the previous image (DESIGN 4a). Slots
therefore alternate A, B, A... from one flash to the next.

On an RP2350 **A2** chip (the diag report shows the revision), copy `pt.uf2`
only to a board that has no partition table yet. Replacing an existing table
there needs picotool (RP2350-E10). Every `firmware.uf2` carries the E10
workaround block, so later copies work on all revisions.

- **BOOTSEL drive (B-15, no driver needed).** Hold **B** (BOOT), tap **R**
  (RESET) and release B. Copy `firmware.uf2` to the `RP2350` drive.
- **picotool (B-16).** Not yet checked with the A/B partition table;
  the BOOTSEL drive is the tested route. Put the board in BOOTSEL as above,
  then run:
  ```bash
  picotool load -x build\release\firmware.uf2
  ```
  If picotool can't see the device, Windows hasn't bound a driver to the
  RP2350 BOOTSEL vendor interface. Run **Zadig**, choose *Options → List All
  Devices*, select **RP2350 Boot (Interface 1)**, pick **WinUSB** and click
  *Install Driver*. Don't replace the driver on the mass-storage interface
  (Interface 0). `picotool load -f` (force reboot into BOOTSEL) only works
  with the `diag` builds, because only they have USB.
- **Debug probe.** Run the VS Code task *Flash with OpenOCD / debug probe*.

## Debugging (B-17)

Connect a Raspberry Pi Debug Probe (CMSIS-DAP) to the XIAO's SWD pads
(SWDIO, SWCLK, GND). In VS Code choose the **Pico Debug (extension
toolchain)** configuration and press F5. Use the second configuration for a
manual setup with `openocd` and `arm-none-eabi-gdb` on `PATH`. The counters
are in `g_diag_ctr[]`, the maximum timings (in CPU cycles at 150 MHz) are
in `g_diag_max_cycles[]`, and the high-water marks are in
`g_diag_rx_hwm[]` / `g_diag_tx_hwm[]`. You can watch them live.

The `diag` builds enable USB serial. It shows up as a standard COM port with
the built-in Windows driver. Its interrupt priority sits below every
UART-related interrupt (B-20).

- **Baud rate:** any. The baud setting has no effect on a USB serial port.
- **DTR:** the port must be opened with DTR on, or the firmware won't send
  anything. Most terminals (PuTTY, `fwstatus.py`) do this automatically.
- **Report timing:** one report per second, starting about a second after
  the port is opened.
- **Two formats.** By default the board prints a **readable report**, so any
  serial terminal (PuTTY, Tera Term, the VS Code serial monitor) shows
  labelled sections for the UARTs, the magnetometer and timing. Each report
  ends with `STATUS: all checks OK` or an `ATTENTION:` list. Type `m` in the
  terminal for compact machine lines (`GROUP key=value`), or `h` to go back.
  The change applies from the next report. `fwstatus.py` and `soak_test.py`
  send `m` themselves when they connect.
- **Reflash from the console.** Type `~` in the terminal and the board
  reboots into its USB bootloader: it drops off USB for half a second (so
  Windows sees a clean unplug), the COM port closes and the **RP2350**
  drive appears, ready for a `.uf2`. `py tools\fwstatus.py COM7 --bootsel`
  does the same from a script. (Release builds have no USB console: use
  the BOOT button.)
- **Magnetometer rate.** Type `r` to step the rate 1000 → 500 → 250 → 200 →
  100 → 50 → 1000 Hz. The report's `Rate` line shows the rate in use, and in the `diag`
  and `diag-pattern` builds a `Noise` line shows the per-axis RMS over the
  last second, in mG. Keep the board still to read sensor noise.
  `py tools\fwstatus.py COM7 --rate 100` sets the rate from a script. The
  setting lasts until the next reset, unless you type `s`.
- **Offset removal.** Type `o` to switch whether the calibrated bridge
  offset is subtracted from the Field values (the default) or not. The
  offset is never taken out of the stored sample: the raw sample always
  includes it. It is subtracted only when a reading is converted to a field,
  by `mag_field()` / `mag_field16()` (the console's Field line uses them
  too), and only once the offset has been calibrated. Each reading records
  the choice in effect when `mag_read_latest()` copied it
  (`offset_apply`), so a change applies from the next reading (the next
  report on the console) and never to half a reading. Calibration carries
  on either way. The Offset line shows which: `calibrated, subtracted from
  Field` or `calibrated, NOT subtracted from Field (o)`.
- **Saving settings.** `s` saves the current rate and offset choice in flash
  as the start-up settings (REQUIREMENTS section 6b). They survive power
  cycles and firmware updates. The `Saved` line shows what is stored. In
  the application, `settings_save_mag_rate(hz)` and
  `settings_save_mag_offset_apply(apply)` do the same (see the stubs in
  `link0_handler()` in `src/app_user.c`). With nothing saved: 1000 Hz
  (`MAG_RATE_DEFAULT_HZ`), offset subtracted (`MAG_OFFSET_APPLY_DEFAULT`), see
  `src/config.h`.
- **Firmware updater (REQUIREMENTS section 6a).** Type `!` and the board
  reboots into its updater on this USB port. The COM port closes and comes
  back. The updater blinks the LED fast and waits 90 s for
  `tools\dfc_update.py`, then boots the firmware again. To update the
  firmware over this port (it goes into the slot that is not running, is
  checked, then booted):
  ```bash
  py tools\dfc_update.py COM13 --enter flash build\diag\firmware.uf2
  ```
  The script refuses an image without the updater info block, one whose
  updater protocol it cannot drive, and (unless overridden) an older firmware
  version (`--allow-downgrade`) or an older updater protocol
  (`--allow-older-updater`). Every protection can be switched off on
  purpose (`--allow-no-info`, `--allow-unsupported-protocol`,
  `--allow-below-floor`, `--no-trial`); each one warns and needs a typed
  `yes`, and `--no-trial` also needs its key typed in (DESIGN 4c).
  Set the version with `-DDFC_FW_VERSION=x.y.z`
  (default 0.1.0) and raise it for every release (DESIGN 4b).
  The new image boots **on trial**. The script reconnects to the new image's
  own updater and confirms it. Only then does it become permanent. If
  anything goes wrong (it doesn't boot, its updater doesn't answer, it's not
  the image that was sent), the board goes back to the previous firmware by
  itself within about 17 s. `--no-confirm` skips the confirm, to watch the
  fallback happen. A `.uf2` copied to the BOOTSEL drive is not on trial.
- **Updating over UART0 or UART1** (how a deployed unit is updated): connect
  a 3.3 V USB-serial adapter (or the pass-through device) to the link, then:
  ```bash
  py tools\dfc_update.py COM20 --uart --enter flash build\release\firmware.uf2
  ```
  `--enter` sends the trigger, 20 consecutive `!`. The user application
  (`app_user.c`) and the test builds react to it on both UARTs. Replace it in
  `app_user.c` if your protocol has its own "enter updater" message. The updater serves only the link that requested it:
  entered from UART0 it ignores UART1, and the other way round. `--baud` (default 921600)
  must match the link. `--block-size` shortens bursts for a pass-through
  device. `tools/sim_board.py` simulates a board over a pty, for testing the
  script on Linux.
- **Hang and crash capture.** In diagnostic builds the yellow LED blinks
  while the firmware runs. If it ever stops for 2 s, a watchdog resets the
  board, and the report's **Last reset** line says where it was stuck, or
  where it crashed. Production builds never reset themselves.
- **Wiring check.** Diagnostic builds also test the magnetometer's SDA/SCL
  wiring at start-up, with no test equipment, and print a conclusion such
  as "swap the D4/D5 wires" or "sensor VDDIO not powered" under the
  magnetometer section. See `docs/VERIFICATION.md` for what each one means.

Read it with:

```bash
py tools\fwstatus.py COM7
```

This shows a dashboard that redraws once a second. It's grouped into UARTs,
magnetometer and timing, shows per-report changes as `(+n)`, and ends with
an **ATTENTION** list in plain language for anything wrong. Options:
- `--scroll`: print each report below the last instead of redrawing.
- `--raw`: show the firmware's own lines.
- `--log run.log`: record every raw line with a timestamp.

## Writing your application

Your code goes in **`src/app_user.c`**. `main.c` initialises everything and
then calls your `app_poll()` once per **1 ms epoch**, just after each tick
(EX-10). While the loop waits for the tick, interrupts stay enabled: UART
bytes keep arriving by DMA and magnetometer samples keep being published.
At each epoch start, the previous epoch's data is ready.

The file already contains three stub handlers, each profiled:
- `mag_handler()`: reads the newest magnetometer sample into `s_mag`,
  `s_mag_xyz[]` and `s_mag_xyz16[]`, and sets `s_mag_new` on epochs that
  bring a new sample;
- `link0_handler()`: forwards UART0 data to UART1. It also holds
  commented-out client-command stubs for setting and saving the
  magnetometer rate and offset choice;
- `link1_handler()`: forwards UART1 data to UART0.

`app_init()` loads the saved settings and applies them
(`settings_apply_startup()`) before the first sample.

Replace the `TODO`s with your own processing. The API calls you'll use:

```c
size_t avail = link_rx_available(LINK_0);       // bytes waiting
size_t n = link_read(LINK_0, buf, sizeof buf);  // never blocks, may return 0
link_write(LINK_1, buf, n);                     // queued in full or rejected (counted)
size_t room = link_tx_free(LINK_1);             // TX queue space

mag_reading_t r;
if (mag_read_latest(&r) && r.s.valid && !r.stale) {
    int32_t xyz[3];
    mag_field(&r, xyz);     // signed counts (16384/G), calibrated offset removed
                            // unless switched off (r.offset_apply, M-4c)
    int16_t xyz16[3];
    mag_field16(&r, xyz16); // same at 16-bit scale (4096/G), for compact messages
}

uint32_t ovf = diag_take(DIAG_L0_RX_OVERFLOW);  // atomic read-and-clear

mag_set_rate_hz(100);            // 1000/500/250/200/100/50 Hz; false if unsupported
uint32_t c = mag_sample_count(); // changes exactly when a new sample arrives
mag_set_offset_apply(false);     // mag_field() leaves the bridge offset in

settings_save_mag_rate(100);            // keep across power cycles (flash)
settings_save_mag_offset_apply(false);  // 0 = ok; no write if unchanged
```

**Saved settings** (`src/nvstore.h`, REQUIREMENTS section 6b): 64 bytes in
flash, today the start-up rate and the offset choice, with room to add more
fields (append only, 0 = default). A save blocks the main loop for about
1 ms, and up to about 400 ms on every 16th save. Call it only on request
(a client command), from `app_poll()`, never from an interrupt. The epochs
it delays are expected (EX-8 exception).

**Timing.** The whole `app_poll()` must finish in under 1 ms (EX-8).
- `main.c` measures every epoch. Build **diag-user** to see it on the
  `EPOCH` status line: `last_us`, `max_us`, `avg_us`, `overrun` (must stay
  0) and `start_max_us` (epoch start after its tick).
- The `PROF` line gives each handler's last/max/avg time in µs.
- To time your own sections, add an id to `src/prof.h` and its name to
  `src/prof.c`, then wrap the code:
  ```c
  PROF_BEGIN(PROF_MY_SECTION);
  my_code();
  PROF_END(PROF_MY_SECTION);
  ```
- With a logic analyzer, D8 is high while each epoch's `app_poll()` runs
  (diag-user).

**Power.** The wait loop in `main.c` has `__wfi();` commented out.
Uncommenting it sleeps the core between interrupts; nothing is missed.

The compile-time parameters (ring sizes, SET/RESET defaults, bus clear,
test pins) are in `src/config.h`. You can change the SET/RESET strategy at
run time from the debugger through `g_mag_sr_mode` (0 single cycle, 1
pulse) and `g_mag_sr_interval`. See docs/DESIGN.md §4.
