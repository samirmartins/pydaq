import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHeaderView, QTableWidgetItem, QWidget
from scipy.linalg import LinAlgError, solve_discrete_are

from ..uis.ui_PYDAQ_lqr_matrices_widget import Ui_Select_LQR_Matrices_Widget
from .error_window_gui import Error_window
from .gui_helpers import GuiSignals


class Select_LQR_Matrices_Widget(QWidget, Ui_Select_LQR_Matrices_Widget):
    dataEntered = Signal(dict)

    def __init__(self, simulate=False, *args):
        super(Select_LQR_Matrices_Widget, self).__init__()
        self.setupUi(self)
        from .presentation import editor_layout, style_dialog

        style_dialog(self)
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))
        self.simulate_mode = simulate

        self.signals = GuiSignals()

        # Standard Matrices (Lookup Dictionary)
        self.default_matrices = {
            "A": np.array([[0.976745, 0.012426], [0.124256, 0.749233]]),
            "B": np.array([[0.009882, 0.000948], [0.000654, 0.125858]]),
            "C": np.eye(2),  # NEW
            "D": np.zeros((2, 2)),  # NEW
            "Q": np.eye(2),  # Identity 2x2
            "R": np.eye(2),
        }

        # Signals
        # connections
        self.spin_states.valueChanged.connect(self.update_sizes)
        self.spin_inputs.valueChanged.connect(self.update_sizes)

        self.select_button.clicked.connect(self.send_data)

        # Default values
        self.spin_states.setValue(2)
        self.spin_inputs.setValue(2)

        self.update_sizes()
        self.select_button.setText("Apply matrices")
        editor_layout(self, "LQR Control   /   Matrices", [self.select_button], "", 1110, 690)
        for key in "ABQRCD":
            table = getattr(self, "table" + key)
            table.setAccessibleName("Matrix " + key)
            table.cellChanged.connect(self._review)
        self.spin_states.valueChanged.connect(self._review)
        self.spin_inputs.valueChanged.connect(self._review)
        self._review()

    def _review(self):
        problem = self._lqr_problem()
        self.select_button.setEnabled(problem is None)
        dimensions = []
        for key in "ABQRCD":
            table = getattr(self, "table" + key)
            dimensions.append(f"{key}     {table.rowCount()} × {table.columnCount()}")
            for row in range(table.rowCount()):
                for col in range(table.columnCount()):
                    item = table.item(row, col)
                    try:
                        float(item.text().replace(",", ".") if item else "")
                    except ValueError:
                        self.context.setText(
                            f"CHECK COEFFICIENT\n\n{key}[{row + 1}, {col + 1}]\n\n"
                            "Enter a number. Blank or invalid cells are read as zero."
                        )
                        return
        if problem:
            self.context.setText("CHECK MATRICES\n\n" + problem)
            return
        self.context.setText(self._gain_text() + "\n\nDIMENSIONS\n\n" + "\n\n".join(dimensions))

    def _gain_text(self):
        """Gain and closed-loop poles of the matrices as they are, before applying them."""
        A, B, K = self._A, self._B, self._K
        poles = np.linalg.eigvals(A - B @ K)
        rows = "\n".join("   ".join(f"{k:.4g}" for k in row) for row in K)
        listed = "\n".join(
            f"{p.real:.4g}{'' if abs(p.imag) < 1e-12 else f' {chr(43) if p.imag > 0 else chr(8722)} {abs(p.imag):.4g}j'}"
            f"   |λ| = {abs(p):.4g}"
            for p in poles
        )
        verdict = (
            "Stable: every |λ| < 1." if np.all(np.abs(poles) < 1) else "Unstable: some |λ| ≥ 1."
        )
        return f"GAIN K\n\n{rows}\n\nCLOSED-LOOP POLES (A − BK)\n\n{listed}\n\n{verdict}"

    def _lqr_problem(self):
        """Return why the LQR gain cannot be computed, or None when it can."""
        A, B, Q, R = (self.read_matrix(getattr(self, "table" + key)) for key in "ABQR")
        if not np.allclose(Q, Q.T):
            return "Q must be symmetric."
        if np.linalg.eigvalsh(Q).min() < -1e-12:
            return "Q must be positive semidefinite."
        if not np.allclose(R, R.T):
            return "R must be symmetric."
        if np.linalg.eigvalsh(R).min() <= 1e-12:
            return "R must be positive definite."
        try:
            P = solve_discrete_are(A, B, Q, R)
        except (LinAlgError, ValueError):
            P = None
        if P is None or not np.all(np.isfinite(P)):
            return "No LQR solution for these matrices. Check that (A, B) is stabilizable."
        # Same gain as LQRControl computes for the session
        self._A, self._B = A, B
        self._K = np.linalg.solve(B.T @ P @ B + R, B.T @ P @ A)
        return None

    def update_sizes(self):
        n = self.spin_states.value()
        m = self.spin_inputs.value()

        self._resize_table(self.tableA, n, n, "A")
        self._resize_table(self.tableB, n, m, "B")
        self._resize_table(self.tableC, n, n, "C")
        self._resize_table(self.tableD, n, m, "D")
        self._resize_table(self.tableQ, n, n, "Q")
        self._resize_table(self.tableR, m, m, "R")

    def _resize_table(self, table, rows, cols, matrix_key=None):
        table.setRowCount(rows)
        table.setColumnCount(cols)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

        for i in range(rows):
            for j in range(cols):
                val = "0.0"
                if matrix_key in self.default_matrices:
                    m = self.default_matrices[matrix_key]
                    if i < m.shape[0] and j < m.shape[1]:
                        # Displaying with dot as global standard
                        val = str(m[i, j])

                if table.item(i, j) is None:
                    table.setItem(i, j, QTableWidgetItem(val))
                else:
                    table.item(i, j).setText(val)

    def read_matrix(self, table):
        rows = table.rowCount()
        cols = table.columnCount()
        M = np.zeros((rows, cols))

        for i in range(rows):
            for j in range(cols):
                item = table.item(i, j)
                if item is None or item.text() == "":
                    value = 0.0
                else:
                    # Accepts both dot and comma, converting to float standard
                    raw_text = item.text().replace(",", ".")
                    try:
                        value = float(raw_text)
                    except ValueError:
                        value = 0.0
                M[i, j] = value
        return M

    def send_data(self):
        try:
            A = self.read_matrix(self.tableA)
            B = self.read_matrix(self.tableB)
            C = self.read_matrix(self.tableC)
            D = self.read_matrix(self.tableD)
            Q = self.read_matrix(self.tableQ)
            R = self.read_matrix(self.tableR)

            data = {
                "A": A,
                "B": B,
                "C": C,
                "D": D,
                "Q": Q,
                "R": R,
                "n": self.spin_states.value(),
                "m": self.spin_inputs.value(),
            }

            self.dataEntered.emit(data)
            self.close()

        except Exception:
            error_w = Error_window()
            error_w.exec()
