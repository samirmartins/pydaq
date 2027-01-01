"""Benchmark the virtual board/plant path; there is no USB or DAQmx transport."""
from time import perf_counter

import numpy as np

from pydaq.utils.arduino_protocol import min_stream_period_us
from pydaq.utils.benchmark import ControlLoad, nice_period, summarize_round_trip

from .boards import VirtualArduinoBoard, VirtualNidaqBoard
from .plants import create_plant

# Aggregate AI conversions/s and maximum updates/s on one AO. These are ceilings,
# not measured USB rates. NI USB-6008 and USB-6211 Specifications, Analog Input/Output:
# https://www.ni.com/docs/en-US/bundle/usb-6008-specs/page/specs.html
# https://www.ni.com/docs/en-US/bundle/usb-6211-specs/page/specs.html
NI_RATE_LIMITS = {"USB-6008": (10000, 150), "USB-6211": (250000, 250000)}


def benchmark_trials(plant_id, family, cfg):
    """Yield bounded worker slices, then return observed service rates and latency."""
    arduino = family == "arduino"
    count = int(cfg.get("channels", 2))
    device = cfg.get("device", "COM1" if arduino else "Dev1")
    terminal = cfg.get("terminal", "Diff")
    limit = 6 if arduino else (4 if device == "Dev1" and terminal == "Diff" else 8)
    if not 1 <= count <= limit:
        raise ValueError(f"Select between 1 and {limit} inputs.")
    window = float(cfg.get("trial_s", 1.))
    if not .001 <= window <= 5:
        raise ValueError("Choose a trial between 0.001 and 5 seconds.")
    board = VirtualArduinoBoard(port=device) if arduino else VirtualNidaqBoard(
        device=device, terminal=terminal)
    board.set_fault(cfg.get("fault"))
    if arduino:
        firmware = board.check_firmware()
        if not firmware["ok"]:
            raise ValueError(firmware["message"])
        label = f"{firmware['board_model']} ({device}, {firmware['version']})"
        profiles = ("precision", "performance") if firmware["version"] == "PYDAQ4" else ("timed",)
    else:
        board.ensure_ready()
        label, profiles = board.device_label, ("timed",)
    pin = "D9" if arduino else "ao0"
    inputs = [f"{'A' if arduino else 'ai'}{j}" for j in range(count)]
    tasks = ["Acquisition"]
    if len(profiles) == 2:
        tasks += ["Open-Loop (Step)", "System Identification"]
    phases = [(task, mode) for task in tasks for mode in profiles] + [("Control", None)]
    workloads = {}
    details = [
        f"PYDAQ Benchmark — simulated ({family.upper()}, {count} ch)",
        f"Board: {label} · plant: {plant_id}",
        f"Inputs: {', '.join(inputs)} · output: {pin} held at 0 V.",
        "Measured in the simulation engine; no USB, physical ADC timing or driver latency is measured.",
        "Acquisition: effective rate = worker throughput capped by the modeled scan limit.",
    ]
    if not arduino:
        ai_rate, ao_rate = NI_RATE_LIMITS[board.model_name]
        details.append(f"Model ceilings: aggregate AI {ai_rate:g} S/s, one AO {ao_rate:g} updates/s.")
    for idx, (task, mode) in enumerate(phases):
        control = task == "Control"
        phase = task if control else f"{task} · {mode.title()}"
        channels = inputs[:1] if task == "System Identification" else inputs
        plant = create_plant(plant_id)
        rng = np.random.default_rng(2026)
        if arduino:
            if profiles == ("timed",):
                model = "MEGA2560" if device == "COM3" else "UNO"
                floor = min_stream_period_us(len(channels), board=model) / 1e6
            else:
                board.adc_profile = mode or cfg.get("adc_profile", "precision")
                floor = board.min_scan_period_us(len(channels)) / 1e6
        else:
            floor = max(len(channels) / ai_rate, 1 / ao_rate if control else 0.)
        ts = float(cfg.get("ts", plant.metadata()["default_ts"])) if control else floor
        if not np.isfinite(ts) or ts <= 0:
            raise ValueError("Choose a finite positive simulation period.")
        ts = max(ts, floor)
        load = ControlLoad(len(channels)) if control else None
        output = None if task == "Acquisition" else pin
        elapsed, scans, held = 0., 0, 0.
        times = []
        duration = 2 * window if control else window
        yield dict(done=False, phase=phase, scans=0, progress=idx / len(phases))
        while elapsed < duration and (not control or scans < 2000):
            start = perf_counter()
            stop = min(.04, duration - elapsed)
            while True:
                cycle_start = perf_counter()
                values = board.step_plant(plant, held, ts, channels=channels, output_channel=output, rng=rng)
                if control:
                    held = load(values["ai"])[0]
                end = perf_counter()
                if control:
                    times.append(end - cycle_start)
                scans += 1
                if end - start >= stop or (control and scans == 2000):
                    break
            elapsed += end - start
            fraction = max(elapsed / duration, scans / 2000 if control else 0)
            yield dict(done=False, phase=phase, scans=scans,
                       progress=(idx + min(fraction, 1.)) / len(phases))
        if not control:
            worker = scans / elapsed
            rate = min(worker, 1 / floor)
            row = dict(scans=scans, elapsed_s=elapsed, worker_hz=worker, effective_hz=rate,
                       board_floor_ms=floor * 1000, simulation_ts_s=ts)
            workloads.setdefault(task, {})[mode] = row
            details.append(f"{phase}: {scans} scans / {elapsed:.3f} s, "
                           f"worker {worker:.1f} Hz, effective {rate:.1f} Hz (Ts ≥ {1e3/rate:.3f} ms).")
    rt = summarize_round_trip(times)
    # A recommendation, not a hardware-qualified round trip or verification on the USB link.
    recommended = nice_period(max(rt.p99 * 1.5, floor, elapsed / scans))
    details += [f"Control: {scans} simulated read/compute/write cycles, "
                f"median {1000*rt.median:.3f} ms, p99 {1000*rt.p99:.3f} ms, worst {1000*rt.worst:.3f} ms.",
                f"Suggested virtual control Ts ≥ {recommended * 1000:g} ms (not a hardware calibration)."]
    yield dict(done=True, progress=1., result=dict(
        acquisition=workloads["Acquisition"], workloads=workloads,
        control=dict(cycles=scans, median_ms=rt.median * 1000, p99_ms=rt.p99 * 1000,
                     worst_ms=rt.worst * 1000, histogram_ms=[1000*t for t in times],
                     recommended_ms=recommended * 1000),
        report_text="\n".join(details),
    ))
