"""Real IEC 62541 OPC UA simulated plant server powered by ``asyncua``.

Exposes dynamic process models (``fopdt``, ``two_tank``, ``thermal``) with
standard Part 8 ``EURange`` / ``EngineeringUnits``, mixed ``Float`` (32-bit)
and ``Double`` (64-bit) variables, Fieldbus ``MODE_BLK_TARGET`` bitmasks,
``Interlock_Trip``, and programmable quality / macrocycle fault injection.
"""

from __future__ import annotations

import asyncio
import datetime
import socket
import threading
import time
from typing import Any, Literal

from pydaq.industrial_sim._clock import new_simulator_loop
from pydaq.industrial_sim.plant_models import DynamicPlant, create_plant


def _reserve_ephemeral_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _status_code_for(ua: Any, quality: str) -> Any:
    if quality == "bad":
        return ua.StatusCode(ua.StatusCodes.BadSensorFailure)
    if quality == "uncertain":
        return ua.StatusCode(ua.StatusCodes.UncertainSensorNotAccurate)
    return ua.StatusCode(ua.StatusCodes.Good)


class OpcUaSimServer:
    """Background OPC UA server backed by a live ``DynamicPlant``."""

    def __init__(
        self,
        *,
        plant_name: str = "two_tank",
        host: str = "127.0.0.1",
        port: int = 0,
        update_period_s: float = 0.05,
        macrocycle_s: float = 0.0,
        noise_std: float = 0.0,
        seed: int = 42,
    ) -> None:
        self.plant_name = plant_name
        self.host = host
        self.port = int(port) if port else _reserve_ephemeral_port(host)
        self.update_period_s = max(0.01, float(update_period_s))
        self.plant: DynamicPlant = create_plant(
            plant_name,
            dt=self.update_period_s,
            noise_std=noise_std,
            seed=seed,
            macrocycle_s=macrocycle_s,
        )
        self.endpoint = f"opc.tcp://{self.host}:{self.port}/pydaq/plant"
        self.node_ids: dict[str, str] = {}
        self._nodes: dict[str, Any] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_event: asyncio.Event | None = None
        self._ready = threading.Event()
        self._start_error: BaseException | None = None
        self._epoch_origin = datetime.datetime.now(datetime.timezone.utc)

    def start(self, *, timeout_s: float = 10.0) -> str:
        """Start the OPC UA server in a background daemon thread and return its endpoint URL."""
        if self._thread is not None and self._thread.is_alive():
            return self.endpoint
        self._ready.clear()
        self._start_error = None
        self._thread = threading.Thread(
            target=self._run_thread, name=f"pydaq-opcua-sim-{self.port}", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(timeout=timeout_s):
            raise TimeoutError(f"[PYDAQ] Timed out waiting for OpcUaSimServer on {self.endpoint}.")
        if self._start_error is not None:
            raise self._start_error
        return self.endpoint

    def stop(self, *, timeout_s: float = 5.0) -> None:
        """Stop the background OPC UA server cleanly."""
        if self._loop is not None and not self._loop.is_closed() and self._stop_event is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
            if self._thread.is_alive():
                raise TimeoutError("Simulator failed to stop")
            self._thread = None
            self._loop = None
            self._stop_event = None

    def set_quality(self, quality: Literal["good", "uncertain", "bad"]) -> None:
        self.plant.faults.quality = quality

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

    async def _add_analog_var(
        self,
        parent: Any,
        idx: int,
        name: str,
        value: float,
        *,
        variant_type: Any,
        writable: bool,
        unit: str,
        low: float,
        high: float,
        ua: Any,
    ) -> Any:
        node = await parent.add_variable(
            idx,
            name,
            float(value),
            varianttype=variant_type,
        )
        if writable:
            await node.set_writable(True)
        await node.add_property(idx, "EURange", ua.Range(Low=float(low), High=float(high)))
        await node.add_property(
            idx, "EngineeringUnits", ua.EUInformation(DisplayName=ua.LocalizedText(unit))
        )
        self.node_ids[name] = node.nodeid.to_string()
        self._nodes[name] = (node, variant_type)
        return node

    async def _build_address_space(self, server: Any, ua: Any) -> None:
        idx = await server.register_namespace("http://pydaq.org/industrial_sim")
        root = await server.nodes.objects.add_object(idx, "PYDAQ_Plant")
        proc = await root.add_object(idx, "Process")
        acts = await root.add_object(idx, "Actuators")
        safe = await root.add_object(idx, "Safety")

        # Expose both standard plant tags and convenient aliases (PV_Level, PV_Flow, MV_Valve)
        # Use Float (32-bit) on PV_Flow and MV_Valve to test VariantType fidelity.
        for pv_name, (unit, lo, hi) in self.plant.output_specs.items():
            vtype = ua.VariantType.Float if pv_name == "PV_Flow" else ua.VariantType.Double
            init_val = self.plant.read_outputs().get(pv_name, lo)
            await self._add_analog_var(
                proc,
                idx,
                pv_name,
                init_val,
                variant_type=vtype,
                writable=False,
                unit=unit,
                low=lo,
                high=hi,
                ua=ua,
            )
            if pv_name == "PV_Level1":
                self.node_ids["PV_Level"] = self.node_ids[pv_name]

        for idx_in, (mv_name, (unit, lo, hi)) in enumerate(self.plant.input_specs.items()):
            vtype = ua.VariantType.Float if idx_in == 0 else ua.VariantType.Double
            await self._add_analog_var(
                acts,
                idx,
                mv_name,
                0.0,
                variant_type=vtype,
                writable=True,
                unit=unit,
                low=lo,
                high=hi,
                ua=ua,
            )
            if idx_in == 0 and "MV_Valve" not in self.node_ids:
                self.node_ids["MV_Valve"] = self.node_ids[mv_name]

        mode_node = await acts.add_variable(
            idx,
            "MODE_BLK_TARGET",
            0x02,  # Foundation Fieldbus RCAS
            varianttype=ua.VariantType.UInt16,
        )
        await mode_node.set_writable(True)
        self.node_ids["MODE_BLK_TARGET"] = mode_node.nodeid.to_string()
        self._nodes["MODE_BLK_TARGET"] = (mode_node, ua.VariantType.UInt16)

        disturbance = await safe.add_variable(
            idx, "Disturbance", 0.0, varianttype=ua.VariantType.Double
        )
        await disturbance.set_writable(True)
        self.node_ids["Disturbance"] = disturbance.nodeid.to_string()
        self._nodes["Disturbance"] = (disturbance, ua.VariantType.Double)
        trip_node = await safe.add_variable(
            idx,
            "Interlock_Trip",
            False,
            varianttype=ua.VariantType.Boolean,
        )
        self.node_ids["Interlock_Trip"] = trip_node.nodeid.to_string()
        self._nodes["Interlock_Trip"] = (trip_node, ua.VariantType.Boolean)

    async def _sync_step(self, ua: Any) -> None:
        if self.plant.faults.latency_s > 0:
            await asyncio.sleep(self.plant.faults.latency_s)
        inputs: dict[str, float] = {}
        for mv_name in self.plant.input_specs:
            node, _ = self._nodes[mv_name]
            val = await node.read_value()
            inputs[mv_name] = float(val)
        self.plant.faults.disturbance = float(await self._nodes["Disturbance"][0].read_value())
        self.plant.write_inputs(inputs)
        self.plant.step(self.update_period_s)

        published, src_rel_s = self.plant.published_snapshot()
        src_ts = self._epoch_origin + datetime.timedelta(seconds=src_rel_s)
        status = _status_code_for(ua, self.plant.faults.quality)
        for pv_name, val in published.items():
            node, vtype = self._nodes[pv_name]
            dv = ua.DataValue(ua.Variant(float(val), vtype))
            dv.StatusCode = status
            dv.SourceTimestamp = src_ts
            await node.write_attribute(ua.AttributeIds.Value, dv)

        trip_node, trip_vtype = self._nodes["Interlock_Trip"]
        await trip_node.write_attribute(
            ua.AttributeIds.Value,
            ua.DataValue(ua.Variant(self.plant.faults.interlock_trip, trip_vtype)),
        )

    async def _serve(self) -> None:
        from asyncua import Server, ua

        server = Server()
        await server.init()
        server.set_endpoint(self.endpoint)
        server.set_server_name("PYDAQ Simulated Industrial Plant (OPC UA)")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        await self._build_address_space(server, ua)

        self._stop_event = asyncio.Event()
        async with server:
            self._ready.set()
            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                await self._sync_step(ua)
                remaining = self.update_period_s - (time.perf_counter() - t0)
                if remaining > 0:
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=remaining)
                    except asyncio.TimeoutError:
                        pass


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plant", choices=["fopdt", "thermal", "two_tank"], default="fopdt")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    sim = OpcUaSimServer(plant_name=args.plant, port=args.port)
    try:
        print(sim.start(), flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        sim.stop()
