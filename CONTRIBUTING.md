Contributing
============

PYDAQ is intended to be a community project. You are more than welcome to contribute!

Bug reporting and New Features
----------------------------
If you find any bugs or have suggestions for new features,
please report them on [issue tracker](https://github.com/samirmartins/pydaq/issues) on GitHub.

Documentation
-------------

Documentation is as important as the library itself and PYDAQ documentation
can be found at [pydaq.org](https://pydaq.org/).
English is not my primary language, so if you spot any typos or awkward phrasing, please do not hesitate to let us know.

Development environment
-----------------------

These are some basic steps to help us with coding:

1. Install and Setup Git on your computer.
3. [Fork PYDAQ](https://help.github.com/articles/fork-a-repo/)
4. [Clone the fork on your local machine](https://help.github.com/articles/cloning-a-repository/)
5. Install it in editable mode using
   ```console
   pip install -e /path/to/pydaq
   ```
6. Create a new branch.
7. Make changes following the coding style of the project (or suggesting improvements).
8. Run the tests (see [Running tests](#running-tests)).
9. Write and/or adapt existing test if needed.
10. Add documentation if needed.
11. Commit.
12. [Push to your fork](https://help.github.com/articles/pushing-to-a-remote/)
13. [Open a pull request!](https://help.github.com/articles/creating-a-pull-request/)

Running tests
-------------

```console
pip install -e ".[test]"
pytest --cov
```

The tests simulate the Arduino and NI-DAQ boards, so no hardware is needed. With a board connected
and the loopback wiring described in `tests/hardware/test_hardware.py`, run `pytest -m hardware`.

---

# PYDAQ Structure

The PyDAQ project is divided into various parts that handle different functionalities.
All the core source code is contained within the `pydaq/` directory.

---

## Relevant Files

Below is a summary of the key files and their roles within the `pydaq/` folder:

| File                     | Description |
|------                    |--------------|
| `pydaq/data_acquisition.py`      | Implements the data acquisition logic and filters. |
| `pydaq/signal_generation.py`     | Implements signal generation. |
| `pydaq/open_loop_experiment.py` | Implements simultaneous excitation and acquisition for steps and custom waveforms. |
| `pydaq/pid_control.py` and `pid_control_window_dialog.py` | Implement the PID control logic. |
| `pydaq/system_identification.py`     | Implements the system model identification logic (`SysIdentPy`). |
| `pydaq/lqr_control.py`   | Implements the LQR control and trajectory tracking logic. |
| `pydaq/data_driven_control.py` | Implements Data-Driven Control (NCbT via `pyncbt`) and `DiscreteFilter`. |

All files include **inline comments** and **function docstrings** to help you understand their purpose and how to safely modify or extend their behavior.

---

## Contributing to Interface Design, Fixing Typos, or Adding Widgets

If your contribution involves **interface design**, **layout adjustments**, or **adding new widgets**,
you’ll be working in the `pydaq/uis/` folder.

The user interfaces are built using [Qt Design Studio](https://doc.qt.io/qtdesignstudio/),
but you can also use the **Qt Designer** that comes with `PySide6` (recommended).

### Editing `.ui` Files

1. Install Qt Design Studio, or install `pyside6`:
   ```bash
   pip install pyside6
   ```
2. Open the desired `.ui` file (for example, `PyDAQ_data_acquisition_Arduino_widget.ui`) in Qt Designer or Qt Design Studio.
3. To export the layout directly to Python, use **"Save As Python File"** inside the Designer.
   Alternatively, you can convert it manually via:
   ```bash
   pyside6-uic NameOfFile.ui -o ui_NameOfFile.py
   ```

### Example Files

| File | Description |
|------|--------------|
| `pydaq/guis/workbench.py` | Main window layout and experiment navigation. |
| `pydaq/uis/PyDAQ_data_acquisition_Arduino_widget.ui` | Layout for the Arduino data acquisition widget. |

---

## Integrating New Widgets

- Keep the generated module in `pydaq/uis/` using the name `ui_<OriginalFileName>.py`. Keep behavior in the corresponding widget in `pydaq/guis/`.
- For a new experiment, register the board widgets in `pydaq/pydaq_global.py` and the route in `pydaq/guis/workbench.py`.

### Policy for `pydaq/uis/`

- **Generated files** (`ui_*.py` compiled via `pyside6-uic` from `.ui` files and `resources_1_rc.py` compiled via `pyside6-rcc`) are excluded from Ruff formatting/linting and coverage in `pyproject.toml`. Edit the source `.ui`/`.qrc` file and regenerate instead of hand-editing generated code.
- **Hand-maintained UI modules** (`ui_PyDAQ_data_driven_control_window_dialog.py` and `ui_PyDAQ_data_driven_control_nidaq_window_dialog.py`) have no backing `.ui` file; keep any new dialog layout logic inside `pydaq/guis/` rather than adding new manual `ui_*.py` files.

### Local Quality Checks

Before opening a pull request, run the same checks enforced by CI:

```bash
ruff check pydaq tests
ruff format --check pydaq tests
mypy
pytest --cov
```

---

## Where to Start When Contributing

If you are unsure where to start contributing:

- **For logic improvements:** check the corresponding `.py` file under `pydaq/`.
- **For UI changes:** explore the `.ui` files in `pydaq/uis/`.
- **For bug fixes:** look into the related functional area (PID, data acquisition, etc.).

Each function and class is **documented** to make it easier to understand the flow before implementing your changes.

---

## Summary

| Area | Folder | What You’ll Find |
|------|---------|------------------|
| Core logic | `pydaq/` | Main Python modules for control, data handling, and modeling |
| Interfaces | `pydaq/uis/` | `.ui` design files for GUI layouts |
| Programming | `pydaq/guis/` | `.py` files generated from `.ui` layouts |
| Utilities | `pydaq/utils/` | Common utility functions and helper methods |
| Documentation | `docs/` | Project documentation and usage guides |
