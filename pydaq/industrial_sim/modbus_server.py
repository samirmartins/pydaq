"""Real Modbus TCP simulated plant server powered by ``pymodbus``.

Maps a live ``DynamicPlant`` (``fopdt``, ``two_tank``, ``thermal``) to standard
Modbus registers:
- Input Registers (FC04):
    - ``ir:0``: primary PV scaled ``uint16`` (x100)
    - ``ir:10..11``: primary PV ``float32`` (ABCD big-endian)
    - ``ir:12..13``: secondary PV ``float32`` (CDAB word-swapped)
    - ``ir:14..15``: flow PV (two-tank model, CDAB word-swapped)
- Holding Registers (FC03/06/16):
    - ``hr:0``: primary MV scaled ``uint16`` (x100)
    - ``hr:10..11``: primary MV ``float32`` (ABCD big-endian)
    - ``hr:12..13``: secondary MV ``float32`` (CDAB word-swapped)
    - ``hr:20``: disturbance ``int16`` (x100)
- Discrete Inputs (FC02): ``di:0`` (``Interlock_Trip``)
- Coils (FC01/05): ``coil:0`` (``Remote_Enable``)
"""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from typing import Any

from pydaq.backends.modbus_backend import decode_registers, encode_registers
from pydaq.industrial_sim._clock import new_simulator_loop
from pydaq.industrial_sim.plant_models import DynamicPlant, create_plant


def _reserve_ephemeral_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


class ModbusTcpSimServer:
    """Background Modbus TCP server backed by a live ``DynamicPlant``."""

    def __init__(
        self,
        *,
        plant_name: str = "fopdt",
        host: str = "127.0.0.1",
        port: int = 0,
        update_period_s: float = 0.02,
        noise_std: float = 0.0,
        seed: int = 42,
    ) -> None:
        self.plant_name = plant_name
        self.host = host
        self.port = int(port) if port else _reserve_ephemeral_port(host)
        self.update_period_s = max(0.01, float(update_period_s))
        self.plant: DynamicPlant = create_plant(
            plant_name, dt=self.update_period_s, noise_std=noise_std, seed=seed
        )
        self._input_names = list(self.plant.input_specs.keys())
        self._output_names = list(self.plant.output_specs.keys())
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_event: asyncio.Event | None = None
        self._ready = threading.Event()
        self._start_error: BaseException | None = None

    def start(self, *, timeout_s: float = 10.0) -> tuple[str, int]:
        if self._thread is not None and self._thread.is_alive():
            return self.host, self.port
        self._last_scaled = 0
        self._ready.clear()
        self._start_error = None
        self._thread = threading.Thread(
            target=self._run_thread, name=f"pydaq-modbus-sim-{self.port}", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(timeout=timeout_s):
            raise TimeoutError(
                f"[PYDAQ] Timed out waiting for ModbusTcpSimServer on {self.host}:{self.port}."
            )
        if self._start_error is not None:
            raise self._start_error
        return self.host, self.port

    def stop(self, *, timeout_s: float = 5.0) -> None:
        if self._loop is not None and not self._loop.is_closed() and self._stop_event is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
            if self._thread.is_alive():
                raise TimeoutError("Simulator failed to stop")
            self._thread = None
            self._loop = None
            self._stop_event = None

    def trigger_interlock(self, tripped: bool = True) -> None:
        self.plant.faults.interlock_trip = bool(tripped)

    def _run_thread(self) -> None:
        loop = new_simulator_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
        except BaseException as exc:
            self._start_error = exc
            self._ready.set()
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            finally:
                loop.close()
                self._loop = None

    async def _get_vals(
        self, srv_ctx: Any, dev_ctx: Any, fc: int, addr: int, count: int
    ) -> list[int]:
        if hasattr(srv_ctx, "async_getValues"):
            return list(await srv_ctx.async_getValues(0, fc, addr, count))
        return list(dev_ctx.getValues(fc, addr, count=count))

    async def _set_vals(
        self, srv_ctx: Any, dev_ctx: Any, fc: int, addr: int, vals: list[int]
    ) -> None:
        if hasattr(srv_ctx, "async_setValues"):
            await srv_ctx.async_setValues(0, fc, addr, vals)
        else:
            dev_ctx.setValues(fc, addr, vals)

    async def _sync_registers(self, srv_ctx: Any, dev_ctx: Any) -> None:
        # Read actuators from Holding Registers (FC03): hr:10 (ABCD), hr:12 (CDAB)
        hr_vals = await self._get_vals(srv_ctx, dev_ctx, 3, 0, 22)
        if self.plant.faults.latency_s > 0:
            await asyncio.sleep(self.plant.faults.latency_s)
        inputs: dict[str, float] = {}
        if self._input_names:
            inputs[self._input_names[0]] = decode_registers(
                hr_vals[10:12], "float32", word_order="big"
            )
        if len(self._input_names) > 1:
            inputs[self._input_names[1]] = decode_registers(
                hr_vals[12:14], "float32", word_order="little"
            )
        enabled = (await self._get_vals(srv_ctx, dev_ctx, 1, 0, 1))[0]
        self.plant.faults.disturbance = decode_registers([hr_vals[20]], "int16") / 100
        if enabled:
            if hr_vals[0] != self._last_scaled:
                inputs[self._input_names[0]] = hr_vals[0] / 100.0
                await self._set_vals(
                    srv_ctx,
                    dev_ctx,
                    3,
                    10,
                    encode_registers(inputs[self._input_names[0]], "float32"),
                )
            self._last_scaled = max(0, min(65535, round(inputs[self._input_names[0]] * 100)))
            if self._last_scaled != hr_vals[0]:
                await self._set_vals(srv_ctx, dev_ctx, 3, 0, [self._last_scaled])
            self.plant.write_inputs(inputs)
        self.plant.step(self.update_period_s)
        outs = self.plant.read_outputs()

        # Write outputs to Input Registers (FC04): ir:0 (u16*100), ir:10 (ABCD), ir:12 (CDAB)
        if self._output_names:
            pv0 = outs[self._output_names[0]]
            u16_0 = int(min(max(round(pv0 * 100.0), 0), 65535))
            await self._set_vals(srv_ctx, dev_ctx, 4, 0, [u16_0])
            await self._set_vals(
                srv_ctx, dev_ctx, 4, 10, encode_registers(pv0, "float32", word_order="big")
            )
        for i, name in enumerate(self._output_names[1:], start=1):
            await self._set_vals(
                srv_ctx,
                dev_ctx,
                4,
                10 + i * 2,
                encode_registers(outs[name], "float32", word_order="little"),
            )
        await self._set_vals(srv_ctx, dev_ctx, 2, 0, [1 if self.plant.faults.interlock_trip else 0])

    async def _serve(self) -> None:
        import pymodbus.datastore as ds
        from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext
        from pymodbus.server import ModbusTcpServer

        ctx_cls = getattr(ds, "ModbusDeviceContext", None) or ds.ModbusSlaveContext
        dev_ctx = ctx_cls(
            di=ModbusSequentialDataBlock(1, [0] * 16),
            co=ModbusSequentialDataBlock(1, [1] + [0] * 15),
            hr=ModbusSequentialDataBlock(1, [0] * 32),
            ir=ModbusSequentialDataBlock(1, [0] * 32),
        )
        # pymodbus >= 3.10 uses devices=, earlier 3.x uses slaves=
        import inspect

        params = inspect.signature(ModbusServerContext.__init__).parameters
        if "devices" in params:
            srv_ctx = ModbusServerContext(devices=dev_ctx, single=True)
        else:
            srv_ctx = ModbusServerContext(slaves=dev_ctx, single=True)

        self._stop_event = asyncio.Event()
        server = ModbusTcpServer(context=srv_ctx, address=(self.host, self.port))
        active_ctx = getattr(server, "context", srv_ctx)
        serve_task = asyncio.create_task(server.serve_forever())
        # Give the socket listener one event-loop turn to bind before signaling ready
        await asyncio.sleep(0.05)
        if serve_task.done():
            raise OSError(
                f"Modbus bind failed at {self.host}:{self.port}"
            ) from serve_task.exception()
        self._ready.set()
        try:
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                await self._sync_registers(active_ctx, dev_ctx)
                remaining = self.update_period_s - (time.perf_counter() - t0)
                if remaining > 0:
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=remaining)
                    except asyncio.TimeoutError:
                        pass
        finally:
            await server.shutdown()
            serve_task.cancel()
            try:
                await serve_task
            except asyncio.CancelledError:
                pass


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plant", choices=["fopdt", "thermal", "two_tank"], default="fopdt")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    sim = ModbusTcpSimServer(plant_name=args.plant, port=args.port)
    try:
        print(sim.start(), flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        sim.stop()
