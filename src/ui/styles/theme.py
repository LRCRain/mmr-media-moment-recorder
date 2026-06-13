from PySide6.QtGui import QColor

class Theme:
    # Palette (Zinc-like Dark Mode)
    BACKGROUND = "#18181B"  # Zinc 900
    SURFACE = "#27272A"     # Zinc 800
    SURFACE_HOVER = "#3F3F46" # Zinc 700
    BORDER = "#52525B"      # Zinc 600
    
    PRIMARY = "#6366F1"     # Indigo 500
    PRIMARY_HOVER = "#818CF8" # Indigo 400
    PRIMARY_PRESSED = "#4F46E5" # Indigo 600
    
    TEXT_MAIN = "#F4F4F5"   # Zinc 100
    TEXT_MUTED = "#A1A1AA"  # Zinc 400
    
    DANGER = "#EF4444"      # Red 500
    SUCCESS = "#22C55E"     # Green 500
    WARNING = "#F59E0B"     # Amber 500
    
    # Event Colors
    EVENT_HIGHLIGHT = "#FCD34D" # Amber 300
    EVENT_LOWLIGHT = "#38BDF8"  # Sky 400
    EVENT_BORED = "#A78BFA"     # Violet 400
    
    # Helpers for QColor
    @staticmethod
    def color(hex_code):
        return QColor(hex_code)
