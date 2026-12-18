# Continuous acquisition and feedback qualification

## Reference and comparison procedure

The PYDAQ3 reference is commit `adfd2a069e1e8ffb5f0a669a3e4b2060149eea49`. The SHA-256 of `pydaq/arduino_code/arduino_code.ino` is `34fdcbbbf89320b5507cdde296dfb1592b5e7ff808f0121595a9eb28f9b6262a`. Use a separate checkout for this reference. Record reference measurements before flashing the candidate on the same board. Keep the host, bridge, driver, cable, waveform, channel order, plot settings and controller load unchanged.

The last PYDAQ3 checkout with extended pins before integration is `bd548621a306fa9bb312abf20e2484e421fb269a`. Its sketch SHA-256 is `aa11d42a07ed5c726160821ca8b2df38b53c31594fed804c7f318170a43ab131`. Use this checkout for the paired hardware run, including pins above A5. The PYDAQ4.1 sketch SHA-256 is `d6adf7cc5b7e686dfe422518b76de03ea262894dbe397c6f43ca18150927d695`.

PYDAQ3 sends 22 + 4N bytes per scan at 500 kbaud (8N1). Its one-channel transport ceiling is 1,923 scans/s. The first one-channel acquisition candidates were 1,111 Hz on Uno and 962 Hz on Mega. These are calculated limits, not measured results.

For each run record the commit, board and serial ID, clock, firmware, USB bridge, driver and OS, transport rate, ADC prescaler, channels and outputs, duration, load, plotting mode, target and measured rates per channel, aggregate throughput, gap and CRC counts, buffer high water, interval error (mean absolute, p99, maximum), loop latency, missed deadlines, CPU and peak RAM. Keep the benchmark details, raw exports and timing metadata with the run. Compute the change as 100 × (candidate / reference − 1) for comparable rates.

## Software qualification

Arduino AVR core 1.8.8 compiled all six target configurations. Flash and static SRAM are bytes from the compiler. Free SRAM includes space needed by the stack. Host CPU time and peak RSS below include a native C++ adapter and Python block decoding. No physical serial interface, ADC, plotting or file export was included in these throughput measurements.

| Target | Flash | Static SRAM | Free SRAM | Host CPU for 3M samples (s) | Peak RSS (KiB) | Simulated rollover | Hardware |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Uno R3 | 10880 | 942 | 1106 | 0.724 | 46952 | Pass | Pending |
| Nano old | 10882 | 942 | 1106 | 0.704 | 47268 | Pass | Pending |
| Nano new | 10882 | 942 | 1106 | 0.724 | 46984 | Pass | Pending |
| Mega 1280 | 11708 | 3860 | 4332 | 0.417 | 47248 | Pass | Pending |
| Mega 2560 | 11896 | 3860 | 4332 | 0.406 | 47292 | Pass | Pending |
| Leonardo | 13068 | 906 | 1654 | 0.719 | 47276 | Pass | Pending |

The native tests compile the sketch with the serial adapter in `tests/avr`. Both Nano bootloader choices use the same runtime code. The stress run injected complete blocks through `conversion(slotUs, code)` with sequential codes starting at 1023 and decreasing by one per channel. Each block was drained through the sketch and decoded by `BlockParser`. All six configurations passed the following checks.

- One through six inputs, at least 1,000 scans per combination at 111 and 17 µs per conversion. These are the shortest candidate slots. They cannot establish the real interrupt service time.
- Three million single-channel conversions at a virtual 20 µs per conversion. The transmitted size per conversion was 2.46 bytes in blocks of 48 or 2.23 bytes in blocks of 96. No sequence, CRC or overflow errors occurred.
- Two channels, 73,001 scans spaced by 60,000 µs including the origin, spanning 4,380,000,000 µs. Elapsed time remained continuous across the 32-bit wrap. The clock was advanced programmatically.

The host tests also inject truncated blocks, bad CRCs, duplicate sequences, missed triggers, stalled readers, queue overflow, corrupt high-speed links and failed control deadlines. The native adapter bypasses AVR registers, interrupt contention, oscillator drift, electrical settling and bridge latency. ADC accuracy and sustained hardware throughput remain unmeasured.

## Interpreting the two cards

The primary input recommendation uses the precision profile. The performance profile requires explicit selection. The four-clock comparison describes the signal presented to each pin. A rail-level input cannot characterize precision. Both profiles use trigger anchors on the board, check average rate within 1%, reject block interval deviations above 8 µs, and require at least 99% host delivery. Acquisition stops on protocol errors. Restart with a fresh session.

The combined control test performs PID, LQR and a three-filter data-driven update on each scan, holds the output low, and requires an acknowledged command before the next scan. It measures the board interval with tolerance of 16 µs or 10% of the period, whichever is larger, and an average rate tolerance of 1%. The control recommendation is a reference workload. Verify actual controller order, calibration expressions and number of outputs separately. D2 through D13 support scheduled feedback and generation. Higher pins use the direct path. Step Response and GetModel preserve their own output event protocol and conservative floors because a timer-only input test cannot qualify a PWM transition or a PRBS queue.

## Regression record

On Linux, Python 3.10.22 and 3.13.9 each passed 437 native and unit tests, 424 simulated device tests and 608 GUI tests. Coverage including branches was 92.83% and 92.85% respectively. Run the three groups sequentially with a separate coverage data file per Python version. Use `python -m coverage run --append -m pytest` with `tests/avr tests/unit`, then `tests/sim`, then `tests/gui`, followed by `python -m coverage report`. Use a fresh data file for each complete pass. Concurrent runs exhausted this machine's memory. A separate single-process run on Python 3.13.9 passed all 1,469 tests with 92.82% coverage and 42 hardware tests deselected.

All 14 documentation source tests passed. A local wheel build contained byte-identical copies of the tested sketch and the new parser, benchmark and calibration modules. Windows and physical-device tests remain pending.

## Physical acceptance matrix

1. Start with Mega 2560 and Uno R3. Test Mega 1280, both Nano bootloaders and Leonardo independently as available. Verify the intended board, safe connections and reset behavior before energizing any outputs.
2. Run both acquisition profiles with one through six inputs. The aggregate goals are 9 and 50 kS/s across all boards. Search beyond either goal where the hardware permits it. Repeat each finalist three times for 60 seconds. Verify the recommended rate for 15 minutes.
3. Characterize accuracy with a calibrated reference and low-impedance signal source. Measure offset, gain, noise, crosstalk after full-scale channel changes and SINAD on a known sine. Record reference uncertainty. Check sampling and output timing against an independent clock. A constant input alone cannot establish effective resolution.
4. Exercise PID, LQR and data-driven loads for 15 minutes each, including actual input/output counts. Capture the physical output edge and the commanded cycle. Compare graph off and on (5 minutes). Exercise stop, disconnect and recovery. Inject overload for up to 2 minutes. Confirm a natural 32-bit microsecond rollover over 73 minutes.
5. Reject lost, duplicated or corrupted samples, unstable queues, deadline misses, unexplained discontinuities and rate error above 1%. Report accuracy separately. Leave untested combinations pending.

No physical PYDAQ4 result is certified by a build or a simulator.
