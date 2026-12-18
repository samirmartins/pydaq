# Continuous acquisition and feedback qualification

## Reference and comparison procedure

The PYDAQ3 reference is commit `adfd2a069e1e8ffb5f0a669a3e4b2060149eea49`. The SHA-256 of `pydaq/arduino_code/arduino_code.ino` is `34fdcbbbf89320b5507cdde296dfb1592b5e7ff808f0121595a9eb28f9b6262a`. Use a separate checkout for this reference. Record reference measurements before flashing the candidate on the same board. Keep the host, bridge, driver, cable, waveform, channel order, plot settings and controller load unchanged.

PYDAQ3 sends 22 + 4N bytes per scan at 500 kbaud (8N1). Its one-channel transport ceiling is 1,923 scans/s. The first one-channel acquisition candidates were 1,111 Hz on Uno and 962 Hz on Mega. These are calculated limits, not measured results.

For each run record the commit, board and serial ID, clock, firmware, USB bridge, driver and OS, transport rate, ADC prescaler, channels and outputs, duration, load, plotting mode, target and measured rates per channel, aggregate throughput, gap and CRC counts, buffer high water, interval error (mean absolute, p99, maximum), loop latency, missed deadlines, CPU and peak RAM. Keep the benchmark details, raw exports and timing metadata with the run. Compute the change as 100 × (candidate / reference − 1) for comparable rates.

## Physical acceptance matrix

1. Start with Mega 2560 and Uno R3. Test Mega 1280, both Nano bootloaders and Leonardo independently as available. Verify the intended board, safe connections and reset behavior before energizing any outputs.
2. Run both acquisition profiles with one through six inputs. The aggregate goals are 9 and 50 kS/s across all boards. Search beyond either goal where the hardware permits it. Repeat each finalist three times for 60 seconds. Verify the recommended rate for 15 minutes.
3. Characterize accuracy with a calibrated reference and low-impedance signal source. Measure offset, gain, noise, crosstalk after full-scale channel changes and SINAD on a known sine. Record reference uncertainty. Check sampling and output timing against an independent clock. A constant input alone cannot establish effective resolution.
4. Exercise PID, LQR and data-driven loads for 15 minutes each, including actual input/output counts. Capture the physical output edge and the commanded cycle. Compare graph off and on (5 minutes). Exercise stop, disconnect and recovery. Inject overload for up to 2 minutes. Confirm a natural 32-bit microsecond rollover over 73 minutes.
5. Reject lost, duplicated or corrupted samples, unstable queues, deadline misses, unexplained discontinuities and rate error above 1%. Report accuracy separately. Leave untested combinations pending.

No physical PYDAQ4 result is certified by a build or a simulator.
