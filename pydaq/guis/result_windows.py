"""Specialized model-result, comparison, and equation windows built on ``realtime_plot``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
from PySide6 import QtCore, QtWidgets

# isort: split
import pyqtgraph as pg

from .realtime_plot import (
    _INK,
    _STYLE,
    _TRACE_WIDTH,
    RealtimePlotWidget,
    _adjust_trace_weight,
    _style_axes,
    _TrackedMainWindow,
)


def show_pid_equation_label(
    layout: QtWidgets.QLayout,
    kp: float | None,
    ki: float | None,
    kd: float | None,
) -> QtWidgets.QLabel | None:
    """Render the active PID control law into a Qt layout using clean HTML/Unicode."""
    parts: list[str] = []
    if kp is not None:
        parts.append(f"{kp:.2f} &middot; <i>e</i>(<i>t</i>)")
    if ki is not None:
        parts.append(f"{ki:.2f} &int;<sub>0</sub><sup><i>t</i></sup> <i>e</i>(&tau;) d&tau;")
    if kd is not None:
        parts.append(f"{kd:.2f} (d/d<i>t</i>) <i>e</i>(<i>t</i>)")
    if not parts:
        return None

    html = "<i>u</i>(<i>t</i>) = " + " + ".join(parts)
    item = layout.itemAt(0)
    if item is not None and isinstance(item.widget(), QtWidgets.QLabel):
        label = item.widget()
        label.setText(html)
        return label
    label = QtWidgets.QLabel(html)
    label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(True)
    label.setStyleSheet(
        "background-color: #D0DFE9; color: #16325F; font-size: 16px; "
        "font-family: Georgia, 'Times New Roman', serif; padding: 10px; "
        "border-radius: 4px;"
    )

    for i in reversed(range(layout.count())):
        item = layout.itemAt(i)
        widget_to_remove = item.widget() if item is not None else None
        if widget_to_remove is not None:
            layout.removeWidget(widget_to_remove)
            widget_to_remove.setParent(None)
    layout.addWidget(label)
    return label


def show_model_results_window(
    y: np.ndarray,
    yhat: np.ndarray,
    residuals: Sequence,
    cross_corr: Sequence,
    metrics_namelist: Sequence[str],
    metrics_vallist: Sequence[str],
    title_main: str = "Free run simulation",
    title_residuals: str = "Residual Analysis - Autocorrelation",
    title_cross_corr: str = "Residual Analysis - Cross-Correlation",
    xlabel_main: str = "Samples",
    ylabel_main: str = "y, y\u0302",
    ylabel_residuals: str = "e\u00b2",
    ylabel_cross_corr: str = "x\u2081e",
    data_color: str = "#4EA8DE",
    model_color: str = "#FF9F1C",
    linewidth: float = 1.8,
    model_panel: Mapping | None = None,
) -> _TrackedMainWindow:
    """Display system identification validation plots, residuals, and metrics table.

    ``model_panel`` adds the model equation, any ARX transfer functions, the ERR table,
    and actions to copy LaTeX, export a Markdown report or save the fitted model.
    """
    win = _TrackedMainWindow(
        "PYDAQ - System Identification Results", size=(1360, 720) if model_panel else (1120, 680)
    )
    central = QtWidgets.QWidget(win)
    h_layout = QtWidgets.QHBoxLayout(central)

    central.setStyleSheet(
        "background: #E3EBF1; color: #16325F;"
        "QPushButton { background: #F5F8FA; border: 1px solid #526C83; border-radius: 4px; padding: 5px 10px; }"
        "QPushButton:hover { background: #CBE4EA; border-color: #005E5D; }"
        "QPushButton:pressed { background: #9FC9D3; border-color: #003D40; padding: 6px 9px 4px 11px; }"
    )
    data_color = _INK.get(data_color, data_color)
    model_color = _INK.get(model_color, model_color)
    linewidth = max(linewidth, _TRACE_WIDTH)
    style = _STYLE
    fg = style["foreground"]

    glw = pg.GraphicsLayoutWidget(parent=central)
    glw.setBackground(style["background"])

    def _style_plot(plot_item: pg.PlotItem, title: str, xlabel: str, ylabel: str) -> None:
        plot_item.setTitle(title, color=style.get("title", fg), size="11pt")
        plot_item.setLabel("bottom", xlabel, color=fg)
        plot_item.setLabel("left", ylabel, color=fg)
        _style_axes(plot_item, style)
        plot_item.setClipToView(True)
        plot_item.setDownsampling(auto=True, mode="peak")

    # Row 0: Free-run simulation spanning both plot columns
    p_main = glw.addPlot(row=1, col=0, colspan=2)
    _style_plot(p_main, title_main, xlabel_main, ylabel_main)
    legend = pg.LegendItem(labelTextColor=fg, colCount=2)
    glw.addItem(legend, row=0, col=0, colspan=2)
    p_main.legend = legend
    y_arr = np.asarray(y, dtype=np.float64).ravel()
    yhat_arr = np.asarray(yhat, dtype=np.float64).ravel()
    p_main.plot(
        np.arange(y_arr.size),
        y_arr,
        pen=pg.mkPen(color=data_color, width=linewidth),
        name="Measured",
    )
    p_main.plot(
        np.arange(yhat_arr.size),
        yhat_arr,
        pen=pg.mkPen(color=model_color, width=linewidth, style=QtCore.Qt.PenStyle.DashLine),
        name="Predicted",
    )

    # Row 1, col 0: Residual autocorrelation
    p_res = glw.addPlot(row=2, col=0)
    _style_plot(p_res, title_residuals, "Lag", ylabel_residuals)
    res_vals = np.asarray(residuals[0], dtype=np.float64).ravel()
    p_res.plot(np.arange(res_vals.size), res_vals, pen=pg.mkPen(color=data_color, width=linewidth))
    if len(residuals) >= 3:
        lo, hi = sorted((float(residuals[1]), float(residuals[2])))
        band = pg.LinearRegionItem(
            values=[lo, hi],
            orientation="horizontal",
            movable=False,
            brush=pg.mkBrush(100, 149, 237, 75),
            pen=pg.mkPen(None),
        )
        p_res.addItem(band)
    p_res.setYRange(-1.0, 1.0)

    # Row 1, col 1: Cross-correlation
    p_cc = glw.addPlot(row=2, col=1)
    _style_plot(p_cc, title_cross_corr, "Lag", ylabel_cross_corr)
    cc_vals = np.asarray(cross_corr[0], dtype=np.float64).ravel()
    p_cc.plot(np.arange(cc_vals.size), cc_vals, pen=pg.mkPen(color=data_color, width=linewidth))
    if len(cross_corr) >= 3:
        lo, hi = sorted((float(cross_corr[1]), float(cross_corr[2])))
        band_cc = pg.LinearRegionItem(
            values=[lo, hi],
            orientation="horizontal",
            movable=False,
            brush=pg.mkBrush(100, 149, 237, 75),
            pen=pg.mkPen(None),
        )
        p_cc.addItem(band_cc)
    p_cc.setYRange(-1.0, 1.0)
    for panel in (p_main, p_res, p_cc):
        for series in panel.listDataItems():
            series.curve.sigPlotChanged.connect(_adjust_trace_weight)
            _adjust_trace_weight(series.curve)

    h_layout.addWidget(glw, stretch=3)

    # Right side: Metrics table
    table = QtWidgets.QTableWidget(len(metrics_namelist), 2, central)
    table.setHorizontalHeaderLabels(["Metrics", "Values"])
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setStyleSheet(
        "QHeaderView::section { background: #C7D7E2; color: #16325F; padding: 5px; }"
    )
    for row_idx, (m_name, m_val) in enumerate(zip(metrics_namelist, metrics_vallist)):
        table.setItem(row_idx, 0, QtWidgets.QTableWidgetItem(str(m_name)))
        table.setItem(row_idx, 1, QtWidgets.QTableWidgetItem(str(m_val)))
    table.horizontalHeader().setStretchLastSection(True)
    table.resizeColumnsToContents()
    if model_panel:
        h_layout.addWidget(_model_panel(win, central, table, model_panel), stretch=2)
    else:
        h_layout.addWidget(table, stretch=1)

    win.setCentralWidget(central)
    win.plot_layout = glw
    win.validation_plot = p_main
    win.metrics_table = table
    win.show_blocking()
    return win


def _result_equation_label(html, parent, *, wrap=True):
    label = QtWidgets.QLabel(html, parent)
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setStyleSheet(
        "font-size: 15px; font-family: Georgia, 'Times New Roman', serif; padding: 2px;"
    )
    return label


def _result_equation_page(blocks, note=None):
    page = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(page)
    layout.setContentsMargins(6, 3, 6, 3)
    if note:
        caption = QtWidgets.QLabel(note, page)
        caption.setWordWrap(True)
        caption.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(caption)
    for block in blocks:
        layout.addWidget(_result_equation_label(block, page, wrap=note is None))
    layout.addStretch()
    view = QtWidgets.QScrollArea()
    view.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    view.setWidgetResizable(True)
    view.setWidget(page)
    return view


def _validation_text(validation):
    rrse = validation["rrse"]
    score = f"{rrse:.4g}" if np.isfinite(rrse) else "Unavailable"
    return (
        f"{validation['model']}\nValidation RRSE {score}\n"
        f"{validation['training']} training samples · {validation['validation']} validation samples"
    )


def _model_panel(win, parent, metrics_table, panel):
    """Side column of the results window: warning, equation, ERR table, metrics and report actions."""
    column = QtWidgets.QWidget(parent)
    layout = QtWidgets.QVBoxLayout(column)
    layout.setContentsMargins(0, 0, 0, 0)
    validation = panel.get("validation")
    if validation:
        win.validation_summary = QtWidgets.QLabel(_validation_text(validation), column)
        win.validation_summary.setWordWrap(True)
        win.validation_summary.setAccessibleName("Validation summary")
        win.validation_summary.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        win.validation_summary.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        win.validation_summary.setStyleSheet(
            "background:#D0DFE9; color:#16325F; padding:10px; font-weight:bold;"
        )
        layout.addWidget(win.validation_summary)
    win.warning = QtWidgets.QLabel(panel.get("warning") or "", column)
    win.warning.setWordWrap(True)
    win.warning.setStyleSheet("color:#85390F; background:#FFF2E9; padding:6px;")
    win.warning.setHidden(not panel.get("warning"))
    layout.addWidget(win.warning)
    if validation:
        layout.addWidget(metrics_table, 1)
    transfers = panel.get("transfers", {})
    if transfers:
        tabs = QtWidgets.QTabWidget(column)
        tabs.setDocumentMode(True)
        tabs.setMinimumHeight(128)
        tabs.setMaximumHeight(156)
        tabs.addTab(_result_equation_page(panel["html_blocks"]), "ARX equation")
        for domain, section in transfers.items():
            blocks = [section["html"]] if "html" in section else []
            tabs.addTab(_result_equation_page(blocks, section["note"]), domain)
        layout.addWidget(tabs, 1)
    else:
        for block in panel["html_blocks"]:
            layout.addWidget(_result_equation_label(block, column))
    header, *rows = panel["err_rows"]
    win.err_table = QtWidgets.QTableWidget(len(rows), len(header), column)
    win.err_table.setHorizontalHeaderLabels(header)
    win.err_table.verticalHeader().setVisible(False)
    win.err_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    win.err_table.setStyleSheet(metrics_table.styleSheet())
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            win.err_table.setItem(r, c, QtWidgets.QTableWidgetItem(str(value).strip()))
    win.err_table.horizontalHeader().setStretchLastSection(True)
    win.err_table.resizeColumnsToContents()
    layout.addWidget(win.err_table, 2)
    if not validation:
        layout.addWidget(metrics_table, 1)
    win.equation_texts = list(panel["equation_texts"])
    win.equation_texts.extend(
        section["latex"] for section in transfers.values() if "latex" in section
    )
    latex = "\n".join(text.strip("$") for text in win.equation_texts[1:])
    copy = QtWidgets.QPushButton("Copy LaTeX", column)
    copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(latex))
    export = QtWidgets.QPushButton("Export report…", column)
    export.clicked.connect(lambda: _export_model_report(win, metrics_table, panel))
    buttons = QtWidgets.QHBoxLayout()
    buttons.addWidget(copy)
    buttons.addWidget(export)
    if save_model := panel.get("save_model"):
        save = QtWidgets.QPushButton("Save model…", column)
        save.clicked.connect(lambda: _export_fitted_model(win, save_model))
        buttons.addWidget(save)
    layout.addLayout(buttons)
    if compare := panel.get("compare"):
        win.compare_button = QtWidgets.QPushButton("Compare models…", column)
        win.compare_button.clicked.connect(lambda: compare(win))
        layout.addWidget(win.compare_button)
    if offline := panel.get("offline"):
        win.offline_button = QtWidgets.QPushButton("Automatic selection…", column)
        win.offline_button.clicked.connect(lambda: offline(win))
        layout.addWidget(win.offline_button)
    if pareto := panel.get("pareto"):
        win.pareto_button = QtWidgets.QPushButton("Pareto analysis…", column)
        win.pareto_button.clicked.connect(lambda: pareto(win))
        layout.addWidget(win.pareto_button)
    return column


def show_identification_comparison(time, measured, predictions, rows, save_candidate, parent):
    win = _TrackedMainWindow(
        "PYDAQ - Compare identification models", size=(920, 620), parent=parent
    )
    win.setWindowFlag(QtCore.Qt.WindowType.Window, True)
    win.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
    page = QtWidgets.QWidget(win)
    page.setStyleSheet(
        "QPushButton { background: #F5F8FA; border: 1px solid #526C83; border-radius: 4px; padding: 5px 10px; }"
        "QPushButton:hover { background: #CBE4EA; border-color: #005E5D; }"
        "QPushButton:pressed { background: #9FC9D3; border-color: #003D40; padding: 6px 9px 4px 11px; }"
    )
    layout = QtWidgets.QVBoxLayout(page)
    summary = QtWidgets.QLabel(f"{len(time)} shared validation samples · Free-run prediction", page)
    layout.addWidget(summary)
    win.plot = RealtimePlotWidget(parent=page)
    win.plot.add_panel("comparison", ylabel="Output", xlabel="Experiment time (s)")
    for (key, label), values in zip(
        (("measured", "Measured"), ("original", "Original"), ("candidate", "Candidate")),
        (measured, *predictions),
    ):
        win.plot.add_curve("comparison", key, label=label, dashed=key != "measured")
        win.plot.update_curve(key, time, values)
    layout.addWidget(win.plot, 1)
    win.table = QtWidgets.QTableWidget(len(rows), 3, page)
    win.table.setHorizontalHeaderLabels(["Model", "Terms", "Validation RRSE"])
    win.table.setVerticalHeaderLabels(["Original", "Candidate"])
    win.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    for index, (label, terms, rrse) in enumerate(rows):
        score = f"{rrse:.5g}" if np.isfinite(rrse) else "Unavailable"
        for column, value in enumerate((label, str(terms), score)):
            cell = QtWidgets.QTableWidgetItem(value)
            cell.setToolTip(value)
            win.table.setItem(index, column, cell)
    win.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
    win.table.resizeColumnToContents(2)
    win.table.setMaximumHeight(105)
    layout.addWidget(win.table)
    save = QtWidgets.QPushButton("Save candidate model…", page)
    save.clicked.connect(lambda: _export_fitted_model(win, save_candidate))
    layout.addWidget(save, alignment=QtCore.Qt.AlignmentFlag.AlignRight)
    win.setCentralWidget(page)
    win.show()
    return win


def _export_fitted_model(win, save_model):
    dialog = QtWidgets.QFileDialog(win, "Save model")
    dialog.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptSave)
    dialog.setNameFilter("SysIdentPy model (*.syspy)")
    dialog.setDefaultSuffix("syspy")
    dialog.selectFile("model.syspy")
    if not dialog.exec():
        return
    try:
        save_model(dialog.selectedFiles()[0])
    except Exception as error:
        QtWidgets.QMessageBox.warning(win, "Could not save model", str(error))


def _export_model_report(win, metrics_table, panel):
    path, _ = QtWidgets.QFileDialog.getSaveFileName(
        win, "Export report", "model_report.md", "Markdown (*.md)"
    )
    if not path:
        return

    def table(rows):
        rows = [[str(v).strip() for v in row] for row in rows]
        return "\n".join(
            [
                "| " + " | ".join(rows[0]) + " |",
                "|" + " --- |" * len(rows[0]),
                *("| " + " | ".join(row) + " |" for row in rows[1:]),
            ]
        )

    metrics = [["Metric", "Value"]] + [
        [metrics_table.item(r, 0).text(), metrics_table.item(r, 1).text()]
        for r in range(metrics_table.rowCount())
    ]
    parts = ["# PYDAQ identification report", ""]
    if panel.get("validation"):
        parts += [
            "## Validation summary",
            "",
            *_validation_text(panel["validation"]).splitlines(),
            "",
        ]
    if panel.get("warning"):
        parts += [f"> {panel['warning']}", ""]
    parts += ["## Model", "", *(f"{text}\n" for text in panel["equation_texts"][1:])]
    for domain, section in panel.get("transfers", {}).items():
        parts += [f"### {domain}", ""]
        if "latex" in section:
            parts += [section["latex"], ""]
        parts += [section["note"], ""]
    parts += [
        "## Regressors",
        "",
        table(panel["err_rows"]),
        "",
        "## Validation metrics",
        "",
        table(metrics),
        "",
    ]
    with open(path, "w", encoding="utf-8") as report:
        report.write("\n".join(parts))


def show_equation_window(
    equation_texts: Sequence[str],
    html_blocks: Sequence[str],
    title: str = "PYDAQ - Mathematical Model",
) -> _TrackedMainWindow:
    """Display the identified mathematical model and its available transfer functions."""
    win = _TrackedMainWindow(title, size=(760, 420))
    win.equation_texts = list(equation_texts)

    central = QtWidgets.QWidget(win)
    central.setStyleSheet("background-color: #D0DFE9; color: #16325F;")
    layout = QtWidgets.QVBoxLayout(central)
    layout.setContentsMargins(24, 20, 24, 20)
    layout.setSpacing(12)

    heading = QtWidgets.QLabel("Mathematical Model", central)
    heading.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    heading.setStyleSheet("font-size: 20px; font-weight: bold; color: #16325F;")
    layout.addWidget(heading)

    divider = QtWidgets.QFrame(central)
    divider.setFrameShape(QtWidgets.QFrame.Shape.HLine)
    divider.setStyleSheet("background-color: #007574; max-height: 2px;")
    layout.addWidget(divider)

    layout.addStretch(1)
    for block in html_blocks:
        lbl = QtWidgets.QLabel(block, central)
        lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setStyleSheet(
            "font-size: 16px; color: #16325F; "
            "font-family: Georgia, 'Times New Roman', serif; padding: 4px;"
        )
        layout.addWidget(lbl)
    layout.addStretch(2)

    scroll = QtWidgets.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(central)
    win.setCentralWidget(scroll)
    win.show_blocking()
    return win
