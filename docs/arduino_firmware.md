---
title: Arduino unified firmware
description: Prepare an Arduino for the PYDAQ serial protocol using the cross-platform
  GUI uploader (Windows and Linux) or the Arduino IDE.
---

# Arduino Unified Firmware

PYDAQ talks to Arduino boards through its own firmware. Upload it once and every PYDAQ tool works with the board: acquisition, filters, signal generation, step response, identification, and PID, LQR and Data-Driven control. Pins are chosen in the interface or in Python; the sketch never needs editing.

## Key Features

* **Inputs and outputs:** up to 6 analog inputs at once and up to 12 outputs per command, from `D2` to the last digital pin of the board. `D0` and `D1` stay reserved for the USB link. Values between 0 V and 5 V need a PWM pin:

    | Board | Analog inputs | PWM pins |
    | --- | --- | --- |
    | Uno | `A0`–`A5` | `D3`, `D5`, `D6`, `D9`, `D10`, `D11` |
    | Nano | `A0`–`A7` | `D3`, `D5`, `D6`, `D9`, `D10`, `D11` |
    | Leonardo | `A0`–`A11` | `D3`, `D5`, `D6`, `D9`, `D10`, `D11`, `D13` |
    | Mega | `A0`–`A15` | `D2`–`D13`, `D44`–`D46` |

    If the board lacks a selected pin, the session does not start and PYDAQ names the available range.
* **Board-timed sampling:** the board times every sample and sends it in numbered frames with a checksum, so lost or corrupted samples are detected.
* **Resolution:** 10-bit ADC (0 to 1023) over 0 V to 5 V.

If PYDAQ reports that the firmware is missing or outdated, upload it again as shown below and press **Check firmware**. A successful check shows the protocol and board, for example `PYDAQ4 · UNO`.

## How to Upload the Firmware

### Method 1: Automated Upload via PYDAQ GUI (Recommended)

<span id="uploading-the-firmware-using-graphical-user-interface-gui"></span><span id="execution-steps"></span>

On Windows and Linux, PYDAQ uploads the firmware itself. It downloads `arduino-cli` the first time if it is not installed.

1. Connect the Arduino by USB and run `pydaq` in a terminal (or `pydaq.gui()` in Python).
2. Choose **Arduino** at the top and open **Hardware Setup** under **Tools**.
3. Select the serial port (**Refresh** if it is missing) and the **Board model**: Uno, Mega (ATmega2560 or ATmega1280), Nano (new or old bootloader) or Leonardo.
4. Press **Upload firmware** and wait for **Upload complete**.

![Arduino firmware — interface preview](img/arduino_firmware_gui.png)

The first upload on a computer also downloads the Arduino core packages. Windows may ask permission to install USB drivers or to access the network; approve only the installations you started.

<figure class="demo-media"><video controls preload="none" poster="/img/arduino_firmware_gui.png" aria-label="Arduino unified firmware — recorded walkthrough"><source src="/img/upload_firmware.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Arduino unified firmware — recorded walkthrough. <a href="/img/upload_firmware.mp4">Download video</a></figcaption></figure>

### Method 2: Manual Upload via Arduino IDE

Use this if the automatic upload fails, for example because of USB permissions:

1. Download [`arduino_code.ino`](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code) and open it in the **Arduino IDE**.
2. Select your board in **Tools > Board** and its port in **Tools > Port**.
3. Press **Upload** and wait for "Done uploading".

## Reading a recording

* `time.dat` has one column per channel, in the order you selected them, in seconds from the first scan. The board reads inputs one after the other in ascending pin order, so columns can differ by tens of microseconds: if `A0` is read 60 µs before `A2`, selecting `A2` then `A0` gives a first row of `0.000060 0.000000`. Gaps stay in the file.
* `timing.json` records the firmware, board, channels, requested and programmed periods, interval statistics, communication errors and whether the timing is valid. Check it before fitting a model.
* Step Response and System Identification save the measured output in `output.dat` (timed by `time.dat`) and the command in volts in `input.dat`. Confirmed output changes are recorded in `output_events_us` in `timing.json`. System Identification also saves sample-by-sample input times in `input_time.dat`. Values that could not be paired are `NaN`.

## Sampling Limits

* PYDAQ checks the sample period against the board and transport. Use the [Performance Benchmark](benchmarking.md) recommendation for the experiment and ADC profile you selected. Check timing after each run.
* Step Response and System Identification can use synchronized blocks for periods up to 10 ms and up to 12 output pins. Older firmware and other configurations retain per-scan timing. On that path, PRBS requires at least 1 ms at 1 Mbaud or faster or with native USB CDC, and 3 ms at 500 kbaud.
* Digital steps and binary excitation switching between 0 and 5 V can use D9. Intermediate PWM levels on Timer1 pins (D9/D10 on Uno, classic Nano and Leonardo, D11/D12 on Mega) require per-scan timing. To use blocks with PWM, move the connection to D3 and select D3 in PYDAQ.
* A recording with missing or corrupt frames, irregular intervals or unconfirmed output changes is kept but not analyzed automatically. Use a longer period and repeat.
* PWM outputs switch at a few hundred hertz (490 Hz or 980 Hz on an Uno). For an intermediate voltage, add a low-pass (RC) filter and use a sample period longer than the PWM period.

## Protocol reference

These details are for firmware and host developers. Using PYDAQ does not require them.

### Scheduled output and feedback

The host asks for `H` and enables the optional scheduler only after receiving `PYDAQ3-S1`. Earlier PYDAQ3 sketches use polling. The S1 scheduler uses the existing `micros()` accumulator and does not reserve a PWM timer. Timestamp resolution, scheduling jitter and electrical settling are different quantities.

- Signal Generation preloads up to 64 digital samples in blocks of 16 with S1. For positive whole-microsecond periods up to 4000 µs on D2–D13, the optional G2 extension uses Timer1 and queues up to 240 samples. It restores the timer after generation. All selected pins share one index. S1 confirms individual samples and G2 confirms blocks of up to 32. The timestamp follows the last pin write. The last sample is held for one period before shutdown.
- PID and LQR acquire scans periodically. Python calculates the action and the board applies it on receipt within the same cycle. Acknowledgements include the session, cycle number, board tick and status.
- The Data-Driven dialog stages the next command before its target scan. The ADC frame identifies the applied command. A missing command at the next deadline stops the schedule. Constant or irregular collection data blocks automatic design.

A stop clears the queue and drives the outputs low. A bad command, stale index, missed control deadline or queue fault also stops the schedule. The communication watchdog runs on the microcontroller. It cannot protect against loss of board power, a stalled processor or external circuit failures. A disconnected generator may finish queued samples before it detects an empty queue.

The S1 command format is `!<op><session><index><payload><crc>\n`. Each integer uses uppercase hexadecimal, with eight digits for session and index and four for CRC-16/XMODEM seeded with 65535. The CRC covers the bytes preceding it. Operations are G (configure generation), B (block), R (run), C (feedback), D (staged excitation) and A (action). Acknowledgements start with A5 5A, followed by three little-endian 32-bit fields, one status byte and a big-endian CRC covering those fields and status.

For G2, `H2` returns `PYDAQ4-G2`. The host probes `H2C` for compact transfers. Older sketches can still use `H2F` below 100 µs or `H2` at longer periods. The host configures generation with `J`, sends `K` blocks (one 16-bit word per pin in ascending order, earliest sample in bit 0) and starts with `R`. At periods up to 100 µs, `H2C` allows `L` refills of up to 64 samples for one or two pins. Each group of 16 samples contains one word per pin in ascending order.

Each A5 47 frame carries the session, first index, status, count and CRC. A nonempty block includes the first measured tick and offsets for the remaining writes. Compact blocks of 16 or 32 samples encode measured offsets relative to the nominal offset rounded down to a multiple of 4 µs. Each four-bit deviation represents −8 to +7 ticks of 4 µs. If any offset cannot be encoded exactly, the board sends up to 16 samples with explicit 16-bit offsets after the first tick. Status 6 requests a refill from the missing index. Status 7 indicates an output queue overflow and status 8 a timestamp queue overflow. If the queue runs dry, the board stops and drives the pins low.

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

Data Acquisition and its digital filters use Timer1 compare B to trigger ADC conversions. The first conversion after enabling the ADC is discarded. Control uses the periodic scheduler with the calculation in Python. Signal Generation uses confirmed write times for the plot, `time_var` and `time.dat`.

For timer blocks, `time.dat` dates the trigger relative to the first trigger. The reconstruction uses contiguous scan indices, the programmed slot and independent block clock checks. The actual analog aperture follows the trigger. Read `timing.json` for the source and channel spacing. Each connection uses timed firmware echoes to estimate the length of one board microsecond against the computer's monotonic clock. The host chooses the nearest equal-slot scan in board ticks. The tolerance is 1% of the requested period or half a microsecond, whichever is larger. Check `programmed_ticks`, `tick_us` and `programmed_us` for the actual setting. The raw origin is in board units. An independent reference is needed to measure absolute clock accuracy. Longer periods outside the timer block range use per-scan timestamps.

The host probes UART rates up to 2 Mbaud with U and validated E replies. Data Acquisition and Signal Generation select the lowest available UART speed with 10% throughput headroom when possible. Signal Generation spaces preload packets before starting the timer. A short echo can pass on a link that corrupts longer frames. Before recording continuous blocks, the host tests accelerated UART rates with at least 8,192 samples on the first selected channel. These samples are discarded. If the test fails, the host retries at a lower speed. Leonardo uses native USB. Command F starts a block stream. The D4 4B prefix precedes session, first scan and trigger anchor (32 bits each), period (16 bits), channel mask, scan count, status and queue depth (one byte each), then ADC codes in scan order. The little-endian payload has a big-endian CRC-16/XMODEM seeded with 65535. A missing scan, checksum error, overflow or clock discontinuity stops acquisition.

In Performance mode, Data Acquisition and the acquisition benchmark probe for packed samples with `HADC`. If the board replies `PYDAQ4-ADC10` and the block holds at least four scans, the host appends `0A` to the F payload. Each group of four samples uses five bytes, one low byte per sample followed by their upper two bits in order from least to most significant. This preserves all 10 ADC bits. Older firmware, shorter blocks and Maximum precision use 16-bit words. Upload the updated firmware and repeat the benchmark to measure the gain on your board.

Compact feedback commands start with FE, followed by output count, session, cycle, pin and duty pairs, and CRC.

### Synchronized excitation

A reply of `PYDAQ4-X1` to `HX` enables synchronized output blocks. The host configures the experiment with `X`, queues variable duty values with `L` or binary values with `P`, and starts the timer with `R`. A step needs only the initial and final levels and the transition index.

The firmware updates the output after sampling the last input in a scan. The next scan observes the effect of that write. The host checks the scan sequence, CRC and write confirmations across block boundaries. Write times refer to the output register update, not the physical edge of a PWM pulse.
