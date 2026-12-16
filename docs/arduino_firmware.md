---
title: Arduino unified firmware
description: Prepare an Arduino for the PYDAQ serial protocol using the cross-platform
  GUI uploader (Windows and Linux) or the Arduino IDE.
---

# Arduino Unified Firmware

To use Arduino boards with PYDAQ, a specific firmware must be flashed onto the microcontroller. This firmware acts as a bridge, translating high-level Python commands into hardware actions, such as reading analog sensors or writing PWM/digital signals.

You only need to upload this code to your Arduino once, and it will work seamlessly across all PYDAQ tools (Get Data, Digital Filters, Send Data, Step Response, Get Model, PID Control, LQR Control, and Data-Driven Control).

## Key Features

* **One Firmware for Everything:** A single `.ino` file handles all data acquisition and control routines simultaneously.
* **Multi-Channel Support:** It supports reading from up to 6 Analog Inputs (`A0` to `A5`) and writing to up to 12 Digital/PWM Outputs (`D2` to `D13`) at the same time. Serial RX/TX pins `D0` and `D1` are protected by the firmware to preserve USB communication; PWM requires PWM-capable pins (`D3`, `D5`, `D6`, `D9`, `D10`, `D11` on Arduino Uno).
* **Dynamic Configuration:** You **do not** need to edit the C++ code to change pins. Channel selection is handled dynamically within your Python script or the PYDAQ GUI.
* **Universal Protocol:** Uses a lightweight, high-speed serial communication protocol based on comma-separated values to ensure fast data rates and low latency.
* **Default Specifications:** Operates with a 10-bit ADC resolution (0 to 1023) mapping to a 0 V to 5 V input/output range.

## How to Upload the Firmware

There are two ways to flash the firmware onto your Arduino board:

### Method 1: Automated Upload via PYDAQ GUI (Recommended)
On both **Windows and Linux**, the easiest way to get your board ready is through the PYDAQ interface. PYDAQ uses `arduino-cli` automatically — if `arduino-cli` is not already installed on your system `PATH` or local cache, PYDAQ downloads the official binary for your operating system on demand and handles board indexing, core installation, compilation, and flashing.

#### Uploading the Firmware using Graphical User Interface (GUI)
Using the GUI to upload the firmware is really straightforward and requires only two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

# Launch the interface
PydaqGui()
```

After this command, the graphical user interface screen will show up, where the user should go to the top menu bar, click on the **Arduino** option, and select **Firmware** to open the flashing interface.

![Arduino firmware gui](img/arduino_firmware_gui.png)

> **⚠️ First-Time Setup Note:** If this is your first time using an Arduino on this computer, PYDAQ will need to download the essential core packages in the background. During this initial process, **Windows may show security prompts** asking for permission to install USB drivers or allow network access. Approve only verified driver installations that you intended to start.

#### Execution Steps:
1. Connect your Arduino to the computer via USB.
2. Launch the PYDAQ GUI using `PydaqGui()`.
3. On the top menu bar, click on **Arduino - Firmware**.
4. Select your board's COM port from the dropdown menu (use the reload button if it doesn't appear).
5. Select your Arduino board model from the **Board** dropdown menu. The available boards are:
   * Arduino Uno
   * Arduino Mega
   * Arduino Nano
   * Arduino Leonardo
6. Click **Upload**. Wait for the progress bar to complete and the success message to appear.

<figure class="demo-media"><video controls preload="none" poster="/img/arduino_firmware_gui.png" aria-label="Arduino unified firmware — recorded demonstration"><source src="/img/upload_firmware.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Arduino unified firmware — recorded demonstration. <a href="/img/upload_firmware.mp4">Download video</a></figcaption></figure>

### Method 2: Manual Upload via Arduino IDE
If you prefer the traditional method or are facing USB permission issues on your operating system:

1. Download the unified firmware from the official repository: [PYDAQ Arduino Code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code).
2. Open the `arduino_code.ino` file in the **Arduino IDE**.
3. Go to `Tools > Board` and select your Arduino model (e.g., Arduino Uno).
4. Go to `Tools > Port` and select the port your board is connected to.
5. Click the **Upload** button (right arrow icon) and wait for the "Done uploading" message.

Once the upload is complete, your board is fully ready to be used with any PYDAQ application!
