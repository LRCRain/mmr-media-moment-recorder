from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QLineEdit, QPushButton, QFormLayout, QCheckBox, 
                               QGroupBox, QComboBox, QSpinBox)
from PySide6.QtCore import Qt, Signal, QSettings

class GlobalSettingsWidget(QWidget):
    settings_changed = Signal() # Emitted when any setting is saved/changed

    def __init__(self):
        super().__init__()
        self.settings = QSettings("Trae", "ReviewMachine")
        self.setup_ui()
        self.load_settings()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Header
        header = QLabel("全局系统设置")
        header.setStyleSheet("font-size: 18px; font-weight: bold; margin-bottom: 10px;")
        layout.addWidget(header)
        
        # Hotkeys Group
        hotkey_group = QGroupBox("全局快捷键")
        form_layout = QFormLayout()
        
        self.input_highlight = QLineEdit("F1")
        self.input_lowlight = QLineEdit("F2")
        self.input_bored = QLineEdit("F3")
        
        form_layout.addRow("高光 (👍):", self.input_highlight)
        form_layout.addRow("低谷 (👎):", self.input_lowlight)
        form_layout.addRow("无聊 (😴):", self.input_bored)
        
        self.btn_reset_hotkeys = QPushButton("重置快捷键")
        self.btn_reset_hotkeys.setToolTip("恢复为默认组合键 (Ctrl+Alt+Shift+F8/F9/F10)\n同时也支持直接按 F13/F14/F15")
        self.btn_reset_hotkeys.clicked.connect(self.reset_hotkeys)
        form_layout.addRow(self.btn_reset_hotkeys)
        
        # Tip label
        tip_label = QLabel("提示：除了上述组合键，您也可以直接将宏按钮映射为 F13/F14/F15，这对于模拟软件更稳定。")
        tip_label.setWordWrap(True)
        tip_label.setStyleSheet("color: #888; font-style: italic; font-size: 11px;")
        form_layout.addRow(tip_label)
        
        hotkey_group.setLayout(form_layout)
        layout.addWidget(hotkey_group)
        
        # General Settings Group
        general_group = QGroupBox("常规设置")
        general_layout = QVBoxLayout()
        
        self.chk_autostart = QCheckBox("开机自启")
        self.chk_minimize_tray = QCheckBox("关闭时最小化到托盘")
        
        # New: Auto Detect
        self.chk_auto_detect = QCheckBox("自动检测运行中应用")
        self.chk_auto_detect.setToolTip("检测到游戏/视频窗口时自动开始监控。")
        
        path_layout = QHBoxLayout()
        path_layout.addWidget(QLabel("快照路径:"))
        self.path_input = QLineEdit("snapshots/")
        self.btn_browse = QPushButton("...")
        path_layout.addWidget(self.path_input)
        path_layout.addWidget(self.btn_browse)
        
        # Default Session Gap
        gap_layout = QHBoxLayout()
        gap_layout.addWidget(QLabel("默认游戏会话间隔:"))
        self.spin_session_gap = QSpinBox()
        self.spin_session_gap.setRange(1, 1440) # 1 min to 24 hours
        self.spin_session_gap.setSuffix(" 分钟")
        self.spin_session_gap.setToolTip("两次游戏截图超过此时间间隔时，将被视为新的游玩会话。")
        gap_layout.addWidget(self.spin_session_gap)
        gap_layout.addStretch()
        
        general_layout.addWidget(self.chk_autostart)
        general_layout.addWidget(self.chk_minimize_tray)
        general_layout.addWidget(self.chk_auto_detect)
        general_layout.addLayout(path_layout)
        general_layout.addLayout(gap_layout)
        
        general_group.setLayout(general_layout)
        layout.addWidget(general_group)
        
        # AI Settings Group
        ai_group = QGroupBox("AI 设置 (DeepSeek)")
        ai_layout = QFormLayout()
        
        self.input_ai_key = QLineEdit()
        self.input_ai_key.setEchoMode(QLineEdit.Password)
        self.input_ai_key.setPlaceholderText("sk-...")
        
        self.input_ai_base = QLineEdit("https://api.deepseek.com")
        
        self.combo_ai_model = QComboBox()
        self.combo_ai_model.addItem("DeepSeek Chat (V3) - 快速/通用", "deepseek-chat")
        self.combo_ai_model.addItem("DeepSeek Reasoner (R1) - 深度推理", "deepseek-reasoner")
        
        ai_layout.addRow("API Key:", self.input_ai_key)
        ai_layout.addRow("Base URL:", self.input_ai_base)
        ai_layout.addRow("模型:", self.combo_ai_model)
        
        ai_group.setLayout(ai_layout)
        layout.addWidget(ai_group)
        
        # Buttons
        btn_layout = QHBoxLayout()
        self.btn_save = QPushButton("保存设置")
        self.btn_save.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold; padding: 5px;")
        self.btn_save.clicked.connect(self.save_settings)
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_save)
        
        layout.addStretch()
        layout.addLayout(btn_layout)

    def load_settings(self):
        self.input_highlight.setText(self.settings.value("hotkeys/highlight", "Ctrl+Alt+Shift+F8"))
        self.input_lowlight.setText(self.settings.value("hotkeys/lowlight", "Ctrl+Alt+Shift+F9"))
        self.input_bored.setText(self.settings.value("hotkeys/bored", "Ctrl+Alt+Shift+F10"))
        
        self.chk_autostart.setChecked(self.settings.value("general/autostart", False, type=bool))
        self.chk_minimize_tray.setChecked(self.settings.value("general/minimize_tray", True, type=bool))
        self.chk_auto_detect.setChecked(self.settings.value("general/auto_detect", False, type=bool))
        
        self.path_input.setText(self.settings.value("general/snapshot_path", "snapshots/"))
        
        gap_sec = self.settings.value("general/default_session_gap", 1800, type=int)
        self.spin_session_gap.setValue(gap_sec // 60)
        
        self.input_ai_key.setText(self.settings.value("ai/deepseek_key", ""))
        self.input_ai_base.setText(self.settings.value("ai/deepseek_base", "https://api.deepseek.com"))
        
        current_model = self.settings.value("ai/deepseek_model", "deepseek-chat")
        index = self.combo_ai_model.findData(current_model)
        if index >= 0:
            self.combo_ai_model.setCurrentIndex(index)

    def reset_hotkeys(self):
        """Reset hotkey inputs to default hardcoded values."""
        self.input_highlight.setText("Ctrl+Alt+Shift+F8")
        self.input_lowlight.setText("Ctrl+Alt+Shift+F9")
        self.input_bored.setText("Ctrl+Alt+Shift+F10")

    def save_settings(self):
        self.settings.setValue("hotkeys/highlight", self.input_highlight.text())
        self.settings.setValue("hotkeys/lowlight", self.input_lowlight.text())
        self.settings.setValue("hotkeys/bored", self.input_bored.text())
        
        self.settings.setValue("general/autostart", self.chk_autostart.isChecked())
        self.settings.setValue("general/minimize_tray", self.chk_minimize_tray.isChecked())
        self.settings.setValue("general/auto_detect", self.chk_auto_detect.isChecked())
        
        self.settings.setValue("general/snapshot_path", self.path_input.text())
        
        self.settings.setValue("general/default_session_gap", self.spin_session_gap.value() * 60)
        
        self.settings.setValue("ai/deepseek_key", self.input_ai_key.text().strip())
        self.settings.setValue("ai/deepseek_base", self.input_ai_base.text().strip())
        self.settings.setValue("ai/deepseek_model", self.combo_ai_model.currentData())
        
        self.settings.sync()
        self.settings_changed.emit()
