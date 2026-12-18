---
title: Arduino unified firmware
description: Prepare an Arduino for the PYDAQ serial protocol using the cross-platform
  GUI uploader (Windows and Linux) or the Arduino IDE.
---

# Arduino Unified Firmware

To use Arduino boards with PYDAQ, a specific firmware must be flashed onto the microcontroller. This firmware acts as a bridge, translating high-level Python commands into hardware actions, such as reading analog sensors or writing PWM/digital signals.

You only need to upload this code to your Arduino once, and it will work seamlessly across all PYDAQ tools (Data Acquisition, Digital Filters, Signal Generation, Step Response, System Identification, PID Control, LQR Control, and Data-Driven Control).

## Key Features

* **One Firmware for Everything:** A single `.ino` file handles all data acquisition and control routines simultaneously.
* **Multi-Channel Support:** It reads up to 6 analog inputs at once, chosen among all inputs of the board (`A0` to `A5` on Uno, `A7` on Nano, `A11` on Leonardo, `A15` on Mega), and writes up to 12 digital/PWM outputs per command, from `D2` to the last pin of the board (`D53` on Mega). Serial RX/TX pins `D0` and `D1` are protected by the firmware to preserve USB communication. PWM requires PWM-capable pins: `D3`, `D5`, `D6`, `D9`, `D10`, `D11` on every board, plus `D13` on Leonardo and `D2` to `D13` and `D44` to `D46` on Mega. The interface lists the pins of every supported board, so pick the ones of yours. When the board does not have a selected input or pin, the session stops before it starts and names the available range.
* **Dynamic Configuration:** You **do not** need to edit the C++ code to change pins. Channel selection is handled dynamically within your Python script or the PYDAQ GUI.
* **Hardware-Timed Sampling:** The board times the samples itself and sends them as numbered binary frames with a checksum, starting at 500000 baud. The firmware records the board clock at each analog input. Frame numbers detect gaps.
* **Default Specifications:** Operates with a 10-bit ADC resolution (0 to 1023) mapping to a 0 V to 5 V input/output range.

**Upgrading from PYDAQ2.1 or earlier** — Select **Tools → Hardware Setup**, upload the bundled sketch for your board, then wait for automatic verification. Use **Check firmware** to repeat it. A successful check names the protocol and the board the firmware reports, for example `PYDAQ4 · UNO`. If the firmware is not detected, check the selected model and bootloader before uploading again. Acquisition and feedback control require PYDAQ3 or later. Signal Generation can still use PYDAQ2.1. There is no automatic upload.

## How to Upload the Firmware

There are two ways to flash the firmware onto your Arduino board:

### Method 1: Automated Upload via PYDAQ GUI (Recommended)
On both **Windows and Linux**, the easiest way to get your board ready is through the PYDAQ interface. PYDAQ uses `arduino-cli` automatically — if `arduino-cli` is not already installed on your system `PATH` or local cache, PYDAQ downloads the official binary for your operating system on demand and handles board indexing, core installation, compilation, and flashing.

#### Uploading the Firmware using Graphical User Interface (GUI)
Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Choose **Arduino** in the device family list at the top, then select **Hardware Setup** under **Tools** in the left rail to open the firmware manager.

![Arduino firmware — interface preview](img/arduino_firmware_gui.png)

> **⚠️ First-Time Setup Note:** If this is your first time using an Arduino on this computer, PYDAQ will need to download the essential core packages in the background. During this initial process, **Windows may show security prompts** asking for permission to install USB drivers or allow network access. Approve only verified driver installations that you intended to start.

#### Execution Steps:
1. Connect your Arduino to the computer via USB.
2. Launch the interface with `pydaq` in your terminal or `pydaq.gui()` in Python.
3. Choose **Arduino** at the top and select **Hardware Setup** under **Tools**.
4. Select your board's COM port (use **Refresh** if it doesn't appear).
5. Select your Arduino board model from the **Board model** dropdown menu. The available boards are:
   * Arduino Uno
   * Arduino Mega
   * Arduino Nano
   * Arduino Leonardo
6. Select **Upload firmware** and wait for **Upload complete**.

<figure class="demo-media"><video controls preload="none" poster="/img/arduino_firmware_gui.png" aria-label="Arduino unified firmware — recorded walkthrough"><source src="/img/upload_firmware.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Arduino unified firmware — recorded walkthrough. <a href="/img/upload_firmware.mp4">Download video</a></figcaption></figure>

### Method 2: Manual Upload via Arduino IDE
If you prefer the traditional method or are facing USB permission issues on your operating system:

1. Download the unified firmware from the official repository: [PYDAQ Arduino Code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code).
2. Open the `arduino_code.ino` file in the **Arduino IDE**.
3. Go to `Tools > Board` and select your Arduino model (e.g., Arduino Uno).
4. Go to `Tools > Port` and select the port your board is connected to.
5. Click the **Upload** button (right arrow icon) and wait for the "Done uploading" message.

Once the upload is complete, your board is fully ready to be used with any PYDAQ application!

## Reading a recording

`time.dat` contains seconds since the first valid ADC scan. Each column follows the requested channel order. The board scans inputs in ascending pin order. For example, if A0 precedes A2 by 60 µs, selecting A2 then A0 gives a first row of `0.000060 0.000000`. Gaps are retained.

For per-scan frames the timestamp is a `micros()` reading immediately before `analogRead()`. The clock has a 4 µs step on the supported 16 MHz AVR targets. The exact ADC aperture and oscillator accuracy require independent calibration.

`timing.json` records firmware, board, channels, clock origin, requested and programmed periods, interval statistics, communication errors and validity. Inspect it before fitting a model. An older file without this sidecar has unknown timing provenance.

Step Response and System Identification omit the initial unexcited scan. `time.dat` follows **output.dat**. `input.dat` gives the equivalent command in volts at that scan. `input_time.dat` dates the last confirmed PWM update, repeated while held. The timestamp refers to completion of the pin writes. Electrical settling depends on the circuit. A command before the first received scan can have negative time. Unknown pairs use `NaN`.

## Sampling Limits

For the PYDAQ3 path at 500000 baud and 8N1 the wire alone takes 20 µs per byte. The host also allows for sequential conversions and firmware work. On Uno the acquisition floors for one through six inputs are 900, 1000, 1100, 1200, 1500 and 1500 µs. Other targets use a conservative bandwidth estimate. Step Response adds 50 µs. System Identification requires at least 3 ms to accommodate PRBS command traffic. These are admission checks. Run [Performance Benchmark](benchmarking.md) and verify each actual experiment, especially with frequent output changes.

Sampling periods are rounded to whole microseconds. A deviation greater than 10% or 16 µs, whichever is larger, invalidates uniform streaming analysis. Missing or corrupt frames and late or unconfirmed changes also prevent automatic analysis. Use a longer period and repeat.

* Outputs between 0 V and 5 V are PWM signals (490 Hz or 980 Hz on an Arduino Uno). Use a low-pass filter, and a sample period longer than the PWM period, when the experiment needs intermediate voltages.

## Protocol reference

These details are for firmware and host developers. Using PYDAQ does not require them.

### Scheduled output and feedback

The host asks for `H` and enables the optional scheduler only after receiving `PYDAQ3-S1`. Earlier PYDAQ3 sketches use polling. The scheduler uses the existing `micros()` accumulator and does not reserve a PWM timer. Timestamp resolution, scheduling jitter and electrical settling are different quantities.

- Signal Generation preloads up to 64 digital samples in blocks of 16. All selected pins share one index. A confirmation returns one queue slot. The timestamp follows the last pin write. The last sample is held for one period before shutdown.
- PID and LQR acquire scans periodically. Python calculates the action and the board applies it on receipt within the same cycle. Acknowledgements include the session, cycle number, board tick and status.
- The Data-Driven dialog stages the next command before its target scan. The ADC frame identifies the applied command. A missing command at the next deadline stops the schedule. Constant or irregular collection data blocks automatic design.

A stop clears the queue and drives the outputs low. A bad command, stale index, missed control deadline or queue fault also stops the schedule. The communication watchdog runs on the microcontroller. It cannot protect against loss of board power, a stalled processor or external circuit failures. A disconnected generator may finish queued samples before it detects an empty queue.

The S1 command format is `!<op><session><index><payload><crc>\n`. Each integer uses uppercase hexadecimal, with eight digits for session and index and four for CRC-16/XMODEM seeded with 65535. The CRC covers the bytes preceding it. Operations are G (configure generation), B (block), R (run), C (feedback), D (staged excitation) and A (action). Acknowledgements start with A5 5A, followed by three little-endian 32-bit fields, one status byte and a big-endian CRC covering those fields and status.

### Serial Protocol

The initial commands are newline-terminated ASCII at 500000 baud. Use `0` before opening another session.

| Command | Action |
|---|---|
| `V` | Presence check, replies `PYDAQ2.1,PYDAQ4.1` on the bundled sketch |
| `T:<nonce>` | Clear outputs, warm the ADC and select measured frames. Replies `PYDAQ3,<nonce>,<board>,<analog inputs>,<digital pins>` |
| `A:<input>,...` | Read these analog inputs (`0` is `A0`) into channels 0, 1, ... Without it, channel N reads AN. `T` and `0` restore the default |
| `S:<period_us>,<mask>` | Start streaming the channels in bits 0–5 |
| `W:<pin>:<value>,...` | Write D2 to the last pin of the board with values from 0 to 255 |
| `Q:<sample>,<pin>:<value>,...` | Apply after a scan. The queue holds 128 pin changes |
| `P:<mask>,<request>\|<pin>:<value>,...` | Optionally actuate, then scan and echo the request number |
| `0` | Stop streaming, clear the queue, switch off outputs and return to legacy mode |

A PYDAQ3 frame has **22 + 4N bytes** for N inputs. After `AA 55`, the fields are mask (bit 7 marks PYDAQ3, bit 6 reports late output), sequence or request (16 bits), session nonce, first tick, applied command index (32 bits each), flags (bit 0 confirms an event, bit 1 signals overflow), event tick (32 bits), N−1 offsets and N ADC readings (16 bits each). Fields are little-endian. CRC-16/CCITT with initial value 0xFFFF covers the payload and is sent high byte first. Legacy clients that skip `T` retain XOR frames. PYDAQ sends `A` only when an input above `A5` is selected, and firmware that replies `PYDAQ3,<nonce>,<board>` without the counts is limited to `A0`–`A5` and `D2`–`D13`; upload the current firmware to use the other inputs and pins.

### Continuous input with PYDAQ4

Data Acquisition and its digital filters use Timer1 compare B to trigger ADC conversions. The first conversion after enabling the ADC is discarded. The firmware restores Timer1 before PWM operations. Step Response and System Identification retain the per-scan path with commanded output events. Control uses the periodic scheduler with the calculation in Python. Signal Generation keeps its confirmed times in memory and on the plot.

For timer blocks, `time.dat` dates the trigger relative to the first trigger. The reconstruction uses contiguous scan indices, the programmed slot and independent block clock checks. The actual analog aperture follows the trigger. Read `timing.json` for the source and channel spacing. Each connection uses timed firmware echoes to estimate the length of one board microsecond against the computer's monotonic clock. The host chooses the nearest equal-slot scan in board ticks. The tolerance is 1% of the requested period or half a microsecond, whichever is larger. Check `programmed_ticks`, `tick_us` and `programmed_us` for the actual setting. The raw origin is in board units. An independent reference is needed to measure absolute clock accuracy. Longer periods outside the timer block range use per-scan timestamps.

The host probes UART rates up to 2 Mbaud with U and validated E replies. Data Acquisition and Signal Generation select the lowest available UART speed with 10% throughput headroom when possible. Signal Generation spaces preload packets before starting the timer. A short echo can pass on a link that corrupts longer frames. Before recording continuous blocks, the host tests accelerated UART rates with at least 8,192 samples on the first selected channel. These samples are discarded. If the test fails, the host retries at a lower speed. Leonardo uses native USB. Command F starts a block stream. The D4 4B prefix precedes session, first scan and trigger anchor (32 bits each), period (16 bits), channel mask, scan count, status and queue depth (one byte each), then 16-bit ADC codes in scan order. The little-endian payload has a big-endian CRC-16/XMODEM seeded with 65535. A missing scan, checksum error, overflow or clock discontinuity stops acquisition. Compact feedback commands start with FE, followed by output count, session, cycle, pin and duty pairs, and CRC.
