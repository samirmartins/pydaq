"""NI-DAQ data-driven control form: defaults and parity with the Arduino form."""

from pydaq.guis import data_driven_control_nidaq_widget as nidaq_tab


def test_default_folder_follows_localized_linux_desktop(qtbot, tmp_path, monkeypatch):
    (tmp_path / "Desktop").rmdir()
    desktop = tmp_path / "Área de Trabalho"
    desktop.mkdir()
    config = tmp_path / ".config"
    config.mkdir()
    (config / "user-dirs.dirs").write_text(
        'XDG_DESKTOP_DIR="$HOME/Área de Trabalho"\n', encoding="utf-8"
    )
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)

    widget = nidaq_tab.Data_Driven_Control_NIDAQ_Widget()
    qtbot.addWidget(widget)

    assert widget.path_line_edit.text() == str(desktop)
