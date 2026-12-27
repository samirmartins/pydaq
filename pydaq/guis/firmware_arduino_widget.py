import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from contextlib import closing
from importlib.resources import files
from pathlib import Path

import serial
from PySide6.QtCore import QSignalBlocker, QThread, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMessageBox, QPushButton, QWidget

# Import generated UI class
from pydaq.uis.ui_PyDAQ_Firmware_Arduino import Ui_Firmware
from pydaq.utils.arduino_boards import BOARDS, NANO, probe_bootloader, usb_model

from .gui_helpers import update_com_ports_combo

ARDUINO_CLI_VERSION = "1.1.1"


def _get_cache_tools_dir() -> Path:
    """Return the per-user cache directory for on-demand arduino-cli downloads."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".cache"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "pydaq" / "tools"


def _arduino_cli_download_url(version: str = ARDUINO_CLI_VERSION) -> tuple[str, str]:
    """Return (url, archive_ext) for the official arduino-cli release matching this OS/arch."""
    machine = platform.machine().lower()
    is_arm64 = machine in ("arm64", "aarch64")
    if sys.platform == "win32":
        return (
            f"https://downloads.arduino.cc/arduino-cli/arduino-cli_{version}_Windows_64bit.zip",
            "zip",
        )
    if sys.platform == "darwin":
        arch = "ARM64" if is_arm64 else "64bit"
        return (
            f"https://downloads.arduino.cc/arduino-cli/arduino-cli_{version}_macOS_{arch}.tar.gz",
            "tar.gz",
        )
    arch = "ARM64" if is_arm64 else "64bit"
    return (
        f"https://downloads.arduino.cc/arduino-cli/arduino-cli_{version}_Linux_{arch}.tar.gz",
        "tar.gz",
    )


def _download_arduino_cli(dest_dir: Path, status_cb=None) -> str:
    """Download and extract the official arduino-cli binary into dest_dir."""
    cli_name = "arduino-cli.exe" if sys.platform == "win32" else "arduino-cli"
    url, ext = _arduino_cli_download_url()
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / cli_name

    if status_cb is not None:
        status_cb("Downloading arduino-cli (first run)...")

    with urllib.request.urlopen(url, timeout=60) as resp:
        data = resp.read()

    with tempfile.TemporaryDirectory() as tmp_dir:
        archive_path = Path(tmp_dir) / f"arduino-cli.{ext}"
        archive_path.write_bytes(data)
        extracted = None
        if ext == "zip":
            with zipfile.ZipFile(archive_path) as zf:
                for member in zf.namelist():
                    if os.path.basename(member) == cli_name:
                        extracted = Path(tmp_dir) / cli_name
                        extracted.write_bytes(zf.read(member))
                        break
        else:
            with tarfile.open(archive_path, "r:gz") as tf:
                for member in tf.getmembers():
                    if os.path.basename(member.name) == cli_name and member.isfile():
                        src = tf.extractfile(member)
                        if src is not None:
                            extracted = Path(tmp_dir) / cli_name
                            extracted.write_bytes(src.read())
                            break
        if extracted is None or not extracted.is_file():
            raise FileNotFoundError(f"{cli_name} not found inside downloaded archive")
        shutil.move(str(extracted), str(target))

    if sys.platform != "win32":
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(target)


class FirmwareUploadWorker(QThread):
    """
    Worker thread that handles heavy subprocess calls.
    Communicates progress checkpoints to the main GUI.
    """

    step_reached = Signal(int)  # Signal to indicate a subprocess has finished
    status_update = Signal(str)
    finished_upload = Signal(bool, str)
    models_found = Signal(tuple)

    def __init__(self, com_port, fqbn=None):
        super().__init__()
        self.com_port = com_port
        self.fqbn = fqbn

    def run(self):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

        try:
            # Resolve paths: bundled binary -> system PATH -> local cache -> on-demand download
            pkg_root = files("pydaq")
            if not (pkg_root / "arduino_code" / "arduino_code.ino").is_file():
                nested_pkg = pkg_root / "pydaq"
                if (nested_pkg / "arduino_code" / "arduino_code.ino").is_file():
                    pkg_root = nested_pkg

            cli_name = "arduino-cli.exe" if sys.platform == "win32" else "arduino-cli"
            cli_path_obj = pkg_root / "tools" / cli_name
            sketch_path_obj = pkg_root / "arduino_code" / "arduino_code.ino"

            cli_path = str(cli_path_obj)
            if not os.path.exists(cli_path):
                system_cli = shutil.which("arduino-cli")
                if system_cli:
                    cli_path = system_cli
            if not os.path.exists(cli_path):
                cached_cli = _get_cache_tools_dir() / cli_name
                if cached_cli.is_file():
                    cli_path = str(cached_cli)
                else:
                    try:
                        cli_path = _download_arduino_cli(
                            _get_cache_tools_dir(), status_cb=self.status_update.emit
                        )
                    except Exception as dl_err:
                        self.finished_upload.emit(
                            False,
                            f"Critical Error: {cli_name} not found in PATH and automatic download failed ({dl_err}). "
                            "Please install arduino-cli manually.",
                        )
                        return
            sketch_path = str(sketch_path_obj)

            # --- PATH VALIDATION ---
            if not os.path.exists(cli_path):
                self.finished_upload.emit(
                    False,
                    f"Critical Error: {cli_name} not found at {cli_path} or in system PATH. "
                    "Please install arduino-cli to upload firmware.",
                )
                return

            if not os.path.exists(sketch_path):
                self.finished_upload.emit(
                    False, f"Critical Error: Firmware sketch not found at {sketch_path}"
                )
                return

            self.status_update.emit("Checking Arduino tools...")
            check = subprocess.run(
                [cli_path, "core", "list"], capture_output=True, text=True, creationflags=flags
            )
            self.step_reached.emit(20)
            if "arduino:avr" not in check.stdout:
                self.status_update.emit("Updating Arduino index...")
                subprocess.run(
                    [cli_path, "config", "init"], capture_output=True, creationflags=flags
                )
                subprocess.run(
                    [cli_path, "core", "update-index"], capture_output=True, creationflags=flags
                )
                self.status_update.emit("Installing AVR core (first run)...")
                res = subprocess.run(
                    [cli_path, "core", "install", "arduino:avr"],
                    capture_output=True,
                    creationflags=flags,
                )
                if res.returncode != 0:
                    # SAFE DECODE
                    err_msg = res.stderr.decode("utf-8", errors="replace")
                    self.finished_upload.emit(False, f"Core installation failed: {err_msg}")
                    return
            self.step_reached.emit(60)

            if not self.fqbn:
                self.status_update.emit("Detecting board model without writing to flash...")
                models = probe_bootloader(cli_path, sketch_path, self.com_port, flags)
                self.models_found.emit(models)
                if len(models) != 1:
                    return
                self.fqbn = BOARDS[models[0]][1]

            # --- STEP 3: Compilation (Target: 85%) ---
            self.status_update.emit("Compiling PyDAQ firmware...")
            res_compile = subprocess.run(
                [cli_path, "compile", "--fqbn", self.fqbn, sketch_path],
                capture_output=True,
                creationflags=flags,
            )
            if res_compile.returncode != 0:
                err_msg = res_compile.stderr.decode("utf-8", errors="replace")
                self.finished_upload.emit(False, f"Compilation failed: {err_msg}")
                return
            self.step_reached.emit(84)

            # --- STEP 4: Upload (Target: 100%) ---
            self.status_update.emit(f"Uploading to {self.com_port}...")
            res_upload = subprocess.run(
                [cli_path, "upload", "-p", self.com_port, "--fqbn", self.fqbn, sketch_path],
                capture_output=True,
                creationflags=flags,
            )
            if res_upload.returncode != 0:
                err_msg = res_upload.stderr.decode("utf-8", errors="replace")

                # --- NEW: User-friendly treatment for locked doors ---
                if "Acesso negado" in err_msg or "Access is denied" in err_msg:
                    self.finished_upload.emit(
                        False,
                        f"Port {self.com_port} is blocked! Please close MATLAB, Serial Monitors, or other scripts using this port and try again.",
                    )
                elif "Permission denied" in err_msg:
                    self.finished_upload.emit(
                        False,
                        f"Permission denied accessing {self.com_port}. On Linux, add your user to the serial group "
                        "(e.g., 'sudo usermod -aG dialout $USER') and log out/in again.",
                    )
                else:
                    self.finished_upload.emit(False, f"Upload failed: {err_msg}")
                return

            self.step_reached.emit(100)
            self.finished_upload.emit(True, "Firmware successfully uploaded!")

        except Exception as e:
            self.finished_upload.emit(False, f"Unexpected worker error: {str(e)}")


class FirmwareCheckWorker(QThread):
    """Check firmware in the background using either identity or full session setup."""

    def __init__(self, port, *, identity_only=False):
        super().__init__()
        self.board = None
        self.port = port
        self.identity_only = identity_only
        self.ready = False
        self.message = (
            "Firmware not detected. Check the model before uploading. If the upload fails, "
            "select the exact model and bootloader; some boards also need a reset."
        )

    def run(self):
        from pydaq.utils.arduino_protocol import BAUD_RATE_V2, negotiate_timing, verify_firmware_v2

        if self.identity_only:
            self._probe_identity(BAUD_RATE_V2)
            return
        try:
            with closing(
                serial.Serial(self.port, BAUD_RATE_V2, timeout=1, write_timeout=1)
            ) as connection:
                ready = verify_firmware_v2(connection)
                if ready:
                    try:
                        board = negotiate_timing(connection, [0]).board
                    except RuntimeError as exc:
                        self.message = str(exc)
                        return
        except OSError as exc:
            self.message = f"Cannot communicate. Close other serial tools and retry.\n\n{exc}"
            return
        if ready:
            self.board = board
            self.ready = True
            self.message = (
                f"Firmware verified: PYDAQ4 · {board}."
                if connection.pydaq4
                else f"Firmware verified: PYDAQ3 · {board}. Select Upload firmware to enable PYDAQ4 ADC profiles."
            )

    def _probe_identity(self, baud):
        from pydaq.utils.arduino_protocol import HANDSHAKE_CMD, set_read_timeout

        options = {"exclusive": True} if os.name == "posix" else {}
        try:
            with closing(
                serial.Serial(baudrate=baud, timeout=1.5, write_timeout=0.2, **options)
            ) as connection:
                connection.port = self.port
                connection.dtr = connection.rts = False
                connection.open()
                # An active stream must not receive version commands.
                if self.isInterruptionRequested() or connection.read(1):
                    return
                set_read_timeout(connection, 0.25)
                # An Uno can still be silent 2.2 s after opening the port.
                for delay_ms in (0, 400, 1000):
                    if delay_ms:
                        self.msleep(delay_ms)
                    if self.isInterruptionRequested():
                        return
                    connection.write(HANDSHAKE_CMD)
                    reply = connection.readline().strip()
                    if reply:
                        break
                if self.isInterruptionRequested():
                    return
                if reply == b"PYDAQ2.1,PYDAQ4.1":
                    self.ready = True
                    connection.pydaq_version = "PYDAQ4.1"
                    connection.pydaq4 = True
                elif reply == b"PYDAQ2.1":
                    connection.write(b"H\n")
                    self.ready = connection.readline().strip() == b"PYDAQ3-S1"
                    connection.pydaq4 = False
                if self.ready and not self.isInterruptionRequested():
                    try:
                        import secrets

                        from pydaq.utils.arduino_blocks import _board_cache_key, calibrate_clock

                        session = secrets.randbits(32)
                        connection.write(f"T:{session}\n".encode())
                        parts = connection.readline().strip().split(b",")
                        if len(parts) in (3, 5) and parts[:2] == [b"PYDAQ3", str(session).encode()]:
                            self.board = parts[2].decode("ascii")
                            if (
                                getattr(connection, "pydaq4", False)
                                and _board_cache_key(connection) is not None
                            ):
                                calibrate_clock(
                                    connection, session, stopped=self.isInterruptionRequested
                                )
                    except Exception:
                        pass
        except OSError:
            return


class FirmwareUploadWidget(QWidget, Ui_Firmware):
    firmware_checked = Signal(str, bool)
    target_invalidated = Signal()

    def __init__(self, *args):
        super(FirmwareUploadWidget, self).__init__(*args)
        self.setupUi(self)
        from .presentation import editor_layout, style_dialog

        style_dialog(self)
        self.setWindowTitle("PyDAQ - Firmware Manager")
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))

        self.usb_models = {}
        self.board_combo.setPlaceholderText("Auto-detect on upload or choose a model")

        # Internal state for smooth progress animation
        self.current_display_value = 0
        self.target_step_value = 0

        # Timer for smooth progress bar transition
        self.smooth_timer = QTimer(self)
        self.smooth_timer.timeout.connect(self._animate_progress)

        # Connect UI signals
        self.upload_button.released.connect(self.start_upload)
        self.reload_devices.released.connect(self.update_com_ports)

        editor_layout(self, "Hardware Setup   /   Arduino", [self.upload_button], "", 920, 540)
        self.widget.hide()
        self.gridLayout.setContentsMargins(24, 20, 24, 20)
        self.label.setText("Arduino firmware")
        self.label.setStyleSheet("font-size:20px; font-weight:bold;")
        self.label_2.setText(
            "1. Connect the board by USB and close any serial monitors.\n\n"
            "2. Check firmware first. This may reset the board and sets PYDAQ outputs to zero.\n\n"
            "3. Upload detects the model or asks you to choose. Upload replaces the current sketch."
        )
        self.label_2.setStyleSheet("font-size:15px;")
        self.label_device.setText("USB port")
        self.label_device.setMaximumWidth(160)
        self.label_3.setText("Board model")
        self.reload_devices.setMaximumWidth(120)
        self.reload_devices.setText("Refresh")
        self.check_button = QPushButton("Check firmware")
        self.gridLayout_2.addWidget(self.check_button, 0, 3)
        self.gridLayout_2.addWidget(self.board_combo, 1, 1, 1, 3)
        self.gridLayout_2.setHorizontalSpacing(12)
        self.cancel_button.setText("Close")
        self.gridLayout_2.setContentsMargins(0, 0, 0, 0)
        self.gridLayout_2.setVerticalSpacing(12)
        self.gridLayout_2.setColumnStretch(1, 1)
        for field in (self.device_combo, self.board_combo, self.reload_devices, self.check_button):
            field.setMinimumHeight(32)
        self.check_button.clicked.connect(self.check_firmware)
        self.device_combo.currentIndexChanged.connect(self._port_changed)
        self.board_combo.currentIndexChanged.connect(self._target)
        self.update_com_ports()

    def _show_models(self, models):
        with QSignalBlocker(self.board_combo):
            self.board_combo.clear()
            for key in models or BOARDS:
                self.board_combo.addItem(*BOARDS[key])
            self.board_combo.setCurrentIndex(0 if len(models) == 1 else -1)

    def _port_changed(self):
        model = self.usb_models.get(self.device_combo.currentData())
        self._show_models((model,) if model else ())
        self._target()

    def _models_found(self, models):
        self._show_models(models)
        if len(models) == 1:
            return
        self.smooth_timer.stop()
        self._set_busy(False)
        self._target()
        self._phase(
            "No firmware written. Select the board model and bootloader, then click Upload firmware."
        )
        self.board_combo.showPopup()

    def _target(self, *_):
        self.progressBar.setValue(0)
        self.upload_button.setText("Upload firmware")
        selected = self.device_combo.currentData()
        self.upload_button.setEnabled(bool(selected))
        self.check_button.setEnabled(bool(selected))
        if not self.device_combo.count():
            self._phase("Connect your Arduino and select Refresh.")
        elif not selected:
            self._phase("Select the correct USB port to continue.")
        else:
            self._phase(
                "Select Check firmware. First-time uploads may take a few minutes to download tools."
            )

    def _phase(self, message):
        port = self.device_combo.currentData() or "No port selected"
        model = self.board_combo.currentText() or self.board_combo.placeholderText()
        self.context.setText(f"UPLOAD TARGET\n\n{port}\n\n{model}\n\n{message}")

    def update_com_ports(self):
        self.target_invalidated.emit()
        previous = self.device_combo.currentData()
        with QSignalBlocker(self.device_combo):
            ports = update_com_ports_combo(self.device_combo)
            self.usb_models = {p.device: usb_model(p) for p in ports}
        self.select_port(previous)

    def select_port(self, port):
        """Use the sole port or an exact match. Leave ambiguous choices blank."""
        combo = self.device_combo
        with QSignalBlocker(combo):
            combo.setCurrentIndex(0 if combo.count() == 1 else combo.findData(port))
        self._port_changed()

    def _set_busy(self, busy):
        for control in (
            self.upload_button,
            self.check_button,
            self.cancel_button,
            self.device_combo,
            self.board_combo,
            self.reload_devices,
        ):
            control.setEnabled(not busy)

    def check_firmware(self):
        if self.check_button.isEnabled():
            self._start_check()

    def _start_check(self, *, after_upload=False):
        self._set_busy(True)
        self._phase("Upload complete. Checking firmware…" if after_upload else "Checking firmware…")
        self._after_upload = after_upload
        self._checker = FirmwareCheckWorker(self.device_combo.currentData())
        self._checker.finished.connect(self._check_finished)
        self._checker.start()

    def _check_finished(self):
        self._set_busy(False)
        check = self._checker
        models = NANO if check.board == "NANO" else (check.board,) if check.board in BOARDS else ()
        if not self._after_upload:
            if models:
                self._show_models(models)
            self._phase(check.message)
            self.firmware_checked.emit(check.port, check.ready)
            return

        target = self.board_combo.currentData()
        verified = check.ready and any(BOARDS[key][1] == target for key in models)
        self.firmware_checked.emit(check.port, verified)
        if verified:
            message = "Firmware successfully uploaded and verified."
            self._phase(message)
            QMessageBox.information(self, "Success", message)
        else:
            reason = (
                f"The board reported {check.board} instead of the selected model."
                if check.ready
                else check.message
            )
            message = f"Upload complete. {reason}\n\nSelect Check firmware to try again."
            self._phase(message)
            QMessageBox.warning(self, "Firmware not verified", message)

    def start_upload(self):
        """Initializes the background upload process."""
        if self.upload_button.text() == "Finished":
            self.close()
            return

        if self.device_combo.currentIndex() == -1:
            QMessageBox.warning(self, "Warning", "Please select a valid COM port.")
            return

        com_port = self.device_combo.currentData()

        if not self.upload_button.isEnabled():
            return
        selected_fqbn = self.board_combo.currentData()
        self.target_invalidated.emit()
        self._set_busy(True)
        self._phase("Preparing the upload...")

        self.current_display_value = 0
        self.target_step_value = 15  # Initial fake progress while starting
        self.progressBar.setValue(0)

        # Start the animation timer (100ms interval)
        self.smooth_timer.start(100)

        # Setup and start background worker with the dynamic FQBN
        self.worker = FirmwareUploadWorker(com_port, fqbn=selected_fqbn)
        self.worker.models_found.connect(self._models_found)
        self.worker.status_update.connect(self._phase)
        self.worker.step_reached.connect(self._on_step_reached)
        self.worker.finished_upload.connect(self.upload_finished)
        self.worker.start()

    def _on_step_reached(self, val):
        """Updates the animation target when a real step is completed."""
        self.target_step_value = val

    def _animate_progress(self):
        """Incrementally increases progress bar value for a smooth visual effect."""
        if self.current_display_value < self.target_step_value:
            self.current_display_value += 1
            self.progressBar.setValue(self.current_display_value)

        # Stop timer if we hit 100%
        if self.current_display_value >= 100:
            self.smooth_timer.stop()

    def upload_finished(self, success, message):
        """Finalizes the UI state based on success or failure."""
        self.smooth_timer.stop()
        if success:
            self.progressBar.setValue(100)
            self.upload_button.setText("Finished")
            self._start_check(after_upload=True)
        else:
            self._set_busy(False)
            self._phase("Upload failed. Check the board and port before retrying.")
            self.progressBar.setValue(0)
            self.upload_button.setText("Retry")
            QMessageBox.critical(self, "Error", message)

    def closeEvent(self, event):
        workers = (getattr(self, "worker", None), getattr(self, "_checker", None))
        if any(worker is not None and worker.isRunning() for worker in workers):
            event.ignore()
            return
        self.smooth_timer.stop()
        event.accept()
