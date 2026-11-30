"""Preferences > Font...: pick the editor font family and size with a live preview."""
from PyQt6.QtGui import QFont, QFontDatabase, QFontInfo
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFontComboBox, QFormLayout,
    QLabel, QPlainTextEdit, QSpinBox, QVBoxLayout,
)

SAMPLE = ("def fibonacci(n):\n    a, b = 0, 1\n    for _ in range(n):\n"
          "        a, b = b, a + b\n    return a   # 0O 1lI {}[]()\n")


class FontDialog(QDialog):
    def __init__(self, family, size, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Editor Font")
        self.resize(520, 360)

        self.family = QFontComboBox()
        self.mono = QCheckBox("Monospaced fonts only")
        self.mono.setChecked(True)
        self.size = QSpinBox()
        self.size.setRange(6, 72)
        self.size.setValue(size)
        self.size.setSuffix(" pt")
        self.preview = QPlainTextEdit(SAMPLE)
        self.preview.setReadOnly(True)

        self.filter_fonts()
        self.family.setCurrentFont(QFont(family))
        if self.family.currentFont().family().lower() != family.lower():
            self.family.setEditText(family)

        form = QFormLayout()
        form.addRow("Font:", self.family)
        form.addRow("", self.mono)
        form.addRow("Size:", self.size)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(QLabel("Preview:"))
        layout.addWidget(self.preview, 1)
        layout.addWidget(buttons)

        self.mono.toggled.connect(self.filter_fonts)
        self.family.currentFontChanged.connect(self.update_preview)
        self.size.valueChanged.connect(self.update_preview)
        self.update_preview()

    def filter_fonts(self, *_):
        current = self.family.currentFont()
        self.family.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts
                                   if self.mono.isChecked() else QFontComboBox.FontFilter.AllFonts)
        self.family.setCurrentFont(current)

    def update_preview(self, *_):
        font = QFont(self.family.currentFont().family(), self.size.value())
        self.preview.setFont(font)

    def values(self):
        return self.family.currentFont().family(), self.size.value()
