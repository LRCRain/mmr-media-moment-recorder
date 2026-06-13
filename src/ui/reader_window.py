from PySide6.QtWidgets import (QWidget, QVBoxLayout, QTextEdit, QLabel,
                               QHBoxLayout, QPushButton)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont

class ReaderWindow(QWidget):
    """
    Simple Novel Reader UI.
    """
    # Signals to notify Handler
    next_page_requested = Signal()
    prev_page_requested = Signal()
    close_requested = Signal()

    def __init__(self, title="Reader"):
        super().__init__()
        self.setWindowTitle(title)
        self.resize(800, 600)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)

        # Header
        self.title_label = QLabel("加载中...")
        self.title_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(self.title_label)

        # Text Area
        self.text_area = QTextEdit()
        self.text_area.setReadOnly(True)
        self.text_area.setFont(QFont("Microsoft YaHei", 12))
        # Hide scrollbar mostly since we use pagination, but keep it for UX if needed
        # self.text_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.text_area)

        # Controls / Status
        control_layout = QHBoxLayout()

        self.btn_prev = QPushButton("上一页 (←)")
        self.btn_prev.clicked.connect(self.prev_page_requested.emit)

        self.progress_label = QLabel("0.00%")

        self.btn_next = QPushButton("下一页 (→)")
        self.btn_next.clicked.connect(self.next_page_requested.emit)

        control_layout.addWidget(self.btn_prev)
        control_layout.addStretch()
        control_layout.addWidget(self.progress_label)
        control_layout.addStretch()
        control_layout.addWidget(self.btn_next)

        layout.addLayout(control_layout)

    def set_content(self, title: str, text: str, progress: float):
        """Update the display content"""
        self.title_label.setText(title)
        self.text_area.setText(text)
        self.progress_label.setText(f"{progress:.2f}%")
        # Scroll to top
        self.text_area.verticalScrollBar().setValue(0)

    def keyPressEvent(self, event):
        """Handle keyboard shortcuts"""
        if event.key() == Qt.Key_Right or event.key() == Qt.Key_Space:
            self.next_page_requested.emit()
        elif event.key() == Qt.Key_Left:
            self.prev_page_requested.emit()
        elif event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.close_requested.emit()
        super().closeEvent(event)
