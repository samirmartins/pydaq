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
* **Multi-Channel Support:** It supports reading from up to 6 Analog Inputs (`A0` to `A5`) and writing to up to 12 Digital/PWM Outputs (`D2` to `D13`) at the same time. Serial RX/TX pins `D0` and `D1` are protected by the firmware to preserve USB communication; PWM requires PWM-capable pins (`D3`, `D5`, `D6`, `D9`, `D10`, `D11` on Arduino Uno).
* **Dynamic Configuration:** You **do not** need to edit the C++ code to change pins. Channel selection is handled dynamically within your Python script or the PYDAQ GUI.
* **Hardware-Timed Sampling:** The board times the samples itself and sends them as numbered binary frames with a checksum, at 500000 baud. PYDAQ uses the number of each frame to compute its time, so a lost frame is reported and never shifts `time.dat`.
* **Default Specifications:** Operates with a 10-bit ADC resolution (0 to 1023) mapping to a 0 V to 5 V input/output range.

> **⚠️ Updating from v0.0.7 or earlier:** version 0.0.8 uses a new serial protocol. Upload the firmware again, otherwise PYDAQ reports that the firmware was not detected.

## Serial Protocol

Commands sent to the board are text lines ending in `\n`:

| Command | Action |
|---|---|
| `V` | Replies `PYDAQ2.1` |
| `S:<period_us>,<mask>` | Streams the analog inputs of the mask (bit 0 = `A0` … bit 5 = `A5`), one frame per period |
| `W:<pin>:<value>,...` or `<pin>:<value>,...` | Sets the outputs `D2` to `D13` (0 to 255) |
| `Q:<sample>,<pin>:<value>,...` | Sets the outputs right after the given sample of the stream is read. The board keeps up to 128 pin changes waiting |
| `P:<mask>\|<pin>:<value>,...` | Sets the outputs (optional) and returns one frame |
| `0` | Stops the stream and turns all outputs off |

Each frame sent by the board is `AA 55`, the mask (1 byte), the sample number (2 bytes), one 2-byte reading per input and a checksum (XOR of the bytes after `AA 55`). Numbers are little-endian. Bit 6 of the mask is set once a `Q` change was applied late.

## Sampling Limits

* Each analog input takes about 56 µs to read on an Arduino Uno. If the board cannot keep the requested period, it skips samples and PYDAQ reports how many were lost. Use [Performance Benchmark](benchmarking.md) to find the limit of your board.
* In **Step Response** and **System Identification**, PYDAQ sends the output changes in advance and the board applies each one at its exact sample, so the delay of the USB cable does not affect the model. PYDAQ warns if a change arrives too late.
* Each change is applied after the inputs are read, about 56 µs per input later. This only matters for sample periods below 1 ms.
* Outputs between 0 V and 5 V are PWM signals (490 Hz or 980 Hz on an Arduino Uno). Use a low-pass filter, and a sample period longer than the PWM period, when the experiment needs intermediate voltages.

## How to Upload the Firmware

There are two ways to flash the firmware onto your Arduino board:

### Method 1: Automated Upload via PYDAQ GUI (Recommended)
On both **Windows and Linux**, the easiest way to get your board ready is through the PYDAQ interface. PYDAQ uses `arduino-cli` automatically — if `arduino-cli` is not already installed on your system `PATH` or local cache, PYDAQ downloads the official binary for your operating system on demand and handles board indexing, core installation, compilation, and flashing.

#### Uploading the Firmware using Graphical User Interface (GUI)
Using the GUI to upload the firmware requires only two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

# Launch the interface
PydaqGui()
```

Choose **Arduino** in the device family list at the top, then select **Hardware Setup** under **Tools** in the left rail to open the firmware manager.

![Arduino firmware — interface preview](img/arduino_firmware_gui.png)

> **⚠️ First-Time Setup Note:** If this is your first time using an Arduino on this computer, PYDAQ will need to download the essential core packages in the background. During this initial process, **Windows may show security prompts** asking for permission to install USB drivers or allow network access. Approve only verified driver installations that you intended to start.

#### Execution Steps:
1. Connect your Arduino to the computer via USB.
2. Launch the PYDAQ GUI using `PydaqGui()`.
3. Choose **Arduino** at the top and select **Hardware Setup** under **Tools**.
4. Select your board's COM port (use **Refresh** if it doesn't appear).
5. Select your Arduino board model from the **Board model** dropdown menu. The available boards are:
   * Arduino Uno
   * Arduino Mega
   * Arduino Nano
   * Arduino Leonardo
6. Select **Upload firmware** and wait for **Upload complete**.

<figure class="demo-media"><video controls preload="none" poster="/img/arduino_firmware_gui.png" aria-label="Arduino unified firmware — illustrative walkthrough"><source src="/img/upload_firmware.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Arduino unified firmware — illustrative walkthrough. <a href="/img/upload_firmware.mp4">Download video</a></figcaption></figure>

### Method 2: Manual Upload via Arduino IDE
If you prefer the traditional method or are facing USB permission issues on your operating system:

1. Download the unified firmware from the official repository: [PYDAQ Arduino Code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code).
2. Open the `arduino_code.ino` file in the **Arduino IDE**.
3. Go to `Tools > Board` and select your Arduino model (e.g., Arduino Uno).
4. Go to `Tools > Port` and select the port your board is connected to.
5. Click the **Upload** button (right arrow icon) and wait for the "Done uploading" message.

Once the upload is complete, your board is fully ready to be used with any PYDAQ application!
