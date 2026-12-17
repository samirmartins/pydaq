"""Native desktop navigation. Forms retain their own signals and experiment state."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Operation:
    key: str
    title: str
    group: str
    forms: tuple
    requires: tuple

    def blocked(self, resources):
        for name in self.requires:
            if not resources.get(name):
                return f"No {name} selected. Check the device and channels."
        return ""


IO = ("inputs", "outputs")
OPERATIONS = (
    Operation("get", "Get data", "Experiments", ("get_ino_placeholder", "get_nidaq_placeholder"), ("inputs",)),
    Operation("send", "Send data", "Experiments", ("send_ino_placeholder", "send_nidaq_placeholder"), ("outputs",)),
    Operation("step", "Step response", "Experiments", ("step_ino_placeholder", "step_nidaq_placeholder"), IO),
    Operation("model", "Get model", "Experiments", ("getm_arduino_placeholder", "getm_nidaq_placeholder"), IO),
    Operation("pid", "PID control", "Control", ("widget_3", "widget_4"), IO),
    Operation("lqr", "LQR control", "Control", ("lqr_arduino_placeholder", "lqr_nidaq_placeholder"), IO),
    Operation("ddc", "Data-driven", "Control", ("data_driven_arduino_placeholder", "data_driven_nidaq_placeholder"), IO),
)
