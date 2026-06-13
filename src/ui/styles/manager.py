from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QFile, QTextStream
import os
from .theme import Theme

class ThemeManager:
    @staticmethod
    def apply_theme(app: QApplication):
        """Applies the global theme to the application."""
        
        # 1. Load QSS
        qss_path = os.path.join(os.path.dirname(__file__), 'style.qss')
        if os.path.exists(qss_path):
            with open(qss_path, 'r', encoding='utf-8') as f:
                qss = f.read()
                app.setStyleSheet(qss)
        else:
            print(f"Warning: Theme file not found at {qss_path}")
            
        # 2. Set Application Palette (Optional fallback for non-styled widgets)
        # We rely mostly on QSS, but setting palette helps with dialogs
        # ... (Skipping for now as QSS covers most)
