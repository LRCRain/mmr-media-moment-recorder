from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, 
                               QPushButton, QLabel, QDialog, QLineEdit, 
                               QComboBox, QFileDialog, QMessageBox, 
                               QCheckBox, QScrollArea, QFrame, 
                               QListWidget, QTabWidget, QSpinBox)
from PySide6.QtCore import Qt, Signal, QSize, QPointF, QRectF, QSettings
from PySide6.QtGui import QPixmap, QPainter, QColor, QPainterPath
from src.core.database import Project, Episode, EventLog, db_proxy, delete_project_completely
from peewee import SqliteDatabase
from src.core.project_manager import ProjectPackageManager
from src.core.data_models import MediaType
from src.core.ai_naming import AINamingService
from src.ui.flow_layout import FlowLayout
from src.ui.cover_editor import CoverEditorDialog
import os
import shutil
import time
import datetime

MEDIA_TYPE_DISPLAY = {
    MediaType.GAME: "游戏",
    MediaType.VIDEO: "本地视频",
    MediaType.WEB_VIDEO: "网页视频",
    MediaType.NOVEL_PC: "小说 (PC)",
    MediaType.NOVEL_MOBILE: "小说 (手机)"
}

class ProjectInfo:
    """Helper class to decouple UI from Database connection"""
    def __init__(self, path, db_project):
        self.id = path  # Use path as unique ID for UI
        self.path = path
        self.name = db_project.name
        self.cover_path = db_project.cover_path
        self.total_duration = db_project.total_duration
        self.last_active = db_project.last_active
        self.content_duration = db_project.content_duration
        self.created_at = db_project.created_at if hasattr(db_project, 'created_at') else datetime.datetime.min
        
        # Detection Info
        self.target_path = db_project.target_path
        self.target_name = db_project.target_name
        self.media_type = db_project.media_type
        self.episode_filenames = [ep.filename for ep in db_project.episodes] if hasattr(db_project, 'episodes') else []
        
        # Resolve relative cover path
        if self.cover_path and not os.path.isabs(self.cover_path):
            self.cover_path = os.path.join(path, self.cover_path)

    def get_latest_screenshot(self):
        # Scan snapshots dir
        snap_dir = os.path.join(self.path, "snapshots")
        if not os.path.exists(snap_dir): return None
        try:
            files = [os.path.join(snap_dir, f) for f in os.listdir(snap_dir) if f.lower().endswith(('.png', '.jpg'))]
            if not files: return None
            return max(files, key=os.path.getmtime)
        except Exception:
            return None

class CreateProjectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新建项目")
        self.resize(600, 500)
        self.ai_service = AINamingService()
        self.episode_data = [] # List of dicts: {filename, path, title, order}
        self.setup_ui()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Project Name
        layout.addWidget(QLabel("项目名称:"))
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("例如: 艾尔登法环受苦记")
        layout.addWidget(self.name_input)
        
        # Save Location
        layout.addWidget(QLabel("保存位置:"))
        loc_layout = QHBoxLayout()
        self.loc_input = QLineEdit()
        self.loc_input.setText(os.path.join(os.getcwd(), "projects")) # Default
        self.btn_browse_loc = QPushButton("浏览...")
        self.btn_browse_loc.clicked.connect(self.browse_location)
        loc_layout.addWidget(self.loc_input)
        loc_layout.addWidget(self.btn_browse_loc)
        layout.addLayout(loc_layout)

        # Media Type
        layout.addWidget(QLabel("媒体类型:"))
        self.type_combo = QComboBox()
        # Add items from MediaType enum
        for m_type in MediaType:
            self.type_combo.addItem(MEDIA_TYPE_DISPLAY.get(m_type, m_type.value), m_type.value)
        self.type_combo.currentIndexChanged.connect(self.on_type_changed)
        layout.addWidget(self.type_combo)
        
        # Source Selection Mode
        self.mode_group = QFrame()
        mode_layout = QVBoxLayout(self.mode_group)
        mode_layout.setContentsMargins(0, 10, 0, 10)
        
        self.lbl_target = QLabel("目标源:")
        mode_layout.addWidget(self.lbl_target)
        
        # Tabs for Source (Single File / Multi-File / Folder)
        self.source_tabs = QTabWidget()
        
        # Tab 1: Single File
        self.tab_single = QWidget()
        single_layout = QHBoxLayout(self.tab_single)
        self.path_input = QLineEdit()
        self.btn_browse = QPushButton("浏览...")
        self.btn_browse.clicked.connect(self.browse_single_file)
        single_layout.addWidget(self.path_input)
        single_layout.addWidget(self.btn_browse)
        self.source_tabs.addTab(self.tab_single, "单文件")
        
        # Tab 2: Multi Files
        self.tab_multi = QWidget()
        multi_layout = QVBoxLayout(self.tab_multi)
        
        multi_btns = QHBoxLayout()
        self.btn_add_files = QPushButton("添加文件...")
        self.btn_add_files.clicked.connect(self.browse_multi_files)
        self.btn_add_folder = QPushButton("添加文件夹...")
        self.btn_add_folder.clicked.connect(self.browse_folder)
        self.btn_clear_list = QPushButton("清空")
        self.btn_clear_list.clicked.connect(self.clear_file_list)
        
        multi_btns.addWidget(self.btn_add_files)
        multi_btns.addWidget(self.btn_add_folder)
        multi_btns.addStretch()
        multi_btns.addWidget(self.btn_clear_list)
        
        multi_layout.addLayout(multi_btns)
        
        # File List
        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QListWidget.ExtendedSelection)
        multi_layout.addWidget(self.file_list)
        
        # AI Naming
        ai_layout = QHBoxLayout()
        self.btn_ai_rename = QPushButton("🤖 AI 智能识别集数")
        self.btn_ai_rename.setToolTip("使用 DeepSeek API 自动分析文件名并生成集数标题")
        self.btn_ai_rename.clicked.connect(self.run_ai_naming)
        ai_layout.addWidget(self.btn_ai_rename)
        ai_layout.addStretch()
        multi_layout.addLayout(ai_layout)
        
        self.source_tabs.addTab(self.tab_multi, "多文件/剧集")
        
        mode_layout.addWidget(self.source_tabs)
        layout.addWidget(self.mode_group)
        
        # Initial state
        self.on_type_changed(0)
        
        # Configs (Optional)
        config_layout = QHBoxLayout()
        self.chk_ocr = QCheckBox("启用 OCR (文字识别)")
        self.chk_ocr.setChecked(True)
        self.chk_snapshot = QCheckBox("启用快照 (截图)")
        self.chk_snapshot.setChecked(True)
        config_layout.addWidget(self.chk_ocr)
        config_layout.addWidget(self.chk_snapshot)
        layout.addLayout(config_layout)
        
        # Buttons
        btn_layout = QHBoxLayout()
        self.btn_create = QPushButton("创建")
        self.btn_create.clicked.connect(self.accept)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addWidget(self.btn_create)
        layout.addLayout(btn_layout)
        
    def browse_location(self):
        folder = QFileDialog.getExistingDirectory(self, "选择保存位置")
        if folder:
            self.loc_input.setText(folder)

    def browse_single_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "选择目标文件")
        if file_path:
            self.path_input.setText(file_path)

    def browse_multi_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "选择视频文件", "", "Video Files (*.mp4 *.mkv *.avi *.mov);;All Files (*)")
        if files:
            self.add_files_to_list(files)
            
    def browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder:
            files = []
            valid_exts = ['.mp4', '.mkv', '.avi', '.mov', '.flv', '.wmv']
            for root, _, filenames in os.walk(folder):
                for f in filenames:
                    if any(f.lower().endswith(ext) for ext in valid_exts):
                        files.append(os.path.join(root, f))
            self.add_files_to_list(files)

    def add_files_to_list(self, file_paths):
        current_count = len(self.episode_data)
        for i, path in enumerate(sorted(file_paths)):
            filename = os.path.basename(path)
            # Default naming
            title = filename
            order = current_count + i + 1
            
            self.episode_data.append({
                "filename": filename,
                "path": path,
                "title": title,
                "order": order
            })
            
            self.update_list_item(len(self.episode_data) - 1)

    def clear_file_list(self):
        self.file_list.clear()
        self.episode_data = []

    def update_list_item(self, index):
        if index >= self.file_list.count():
            self.file_list.addItem("")
            
        data = self.episode_data[index]
        item = self.file_list.item(index)
        item.setText(f"{data['order']}. {data['title']} ({data['filename']})")
        item.setData(Qt.UserRole, data)

    def run_ai_naming(self):
        if not self.episode_data:
            return
            
        filenames = [d['filename'] for d in self.episode_data]
        
        self.btn_ai_rename.setText("正在分析...")
        self.btn_ai_rename.setEnabled(False)
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        
        try:
            results = self.ai_service.parse_filenames(filenames)
            
            # Map results back to episode_data
            # We assume results match filenames or we map by filename
            result_map = {r['filename']: r for r in results}
            
            for item in self.episode_data:
                fname = item['filename']
                if fname in result_map:
                    res = result_map[fname]
                    item['title'] = res['title']
                    item['order'] = res['order']
            
            # Re-sort by order
            self.episode_data.sort(key=lambda x: x['order'])
            
            # Refresh List
            self.file_list.clear()
            for i in range(len(self.episode_data)):
                self.update_list_item(i)
                
            QMessageBox.information(self, "AI 识别完成", f"已成功分析 {len(results)} 个文件。")
            
        except Exception as e:
            QMessageBox.critical(self, "AI 识别失败", f"错误: {str(e)}")
        finally:
            self.btn_ai_rename.setText("🤖 AI 智能识别集数")
            self.btn_ai_rename.setEnabled(True)

    def on_type_changed(self, _):
        media_type = self.type_combo.currentData()
        if media_type == MediaType.WEB_VIDEO.value:
            self.lbl_target.setText("起始 URL (可选):")
            self.path_input.setPlaceholderText("例如: https://www.bilibili.com")
            self.btn_browse.setEnabled(False)
            self.source_tabs.setTabEnabled(1, False)
            self.source_tabs.setCurrentIndex(0)
        elif media_type == MediaType.VIDEO.value:
            self.lbl_target.setText("目标源:")
            self.btn_browse.setEnabled(True)
            self.source_tabs.setTabEnabled(1, True)
        else:
            self.lbl_target.setText("目标路径 (Exe/视频/文本):")
            self.path_input.setPlaceholderText("")
            self.btn_browse.setEnabled(True)
            self.source_tabs.setTabEnabled(1, False)
            self.source_tabs.setCurrentIndex(0)

    def get_data(self):
        # Determine mode
        is_multi = self.source_tabs.currentIndex() == 1 and self.source_tabs.isTabEnabled(1)
        
        target_path = ""
        target_name = "Unknown"
        episodes = []
        
        if is_multi:
            # Use first file as main target_path (for compatibility)
            if self.episode_data:
                target_path = self.episode_data[0]['path']
                target_name = "Multiple Episodes"
                episodes = self.episode_data
        else:
            target_path = self.path_input.text()
            target_name = os.path.basename(target_path) if target_path else "Unknown"
            
            # If single file is video, create one episode entry
            media_type = self.type_combo.currentData()
            if media_type == MediaType.VIDEO.value and target_path:
                episodes.append({
                    "filename": os.path.basename(target_path),
                    "path": target_path,
                    "title": os.path.basename(target_path),
                    "order": 1
                })

        return {
            "name": self.name_input.text(),
            "parent_dir": self.loc_input.text(),
            "media_type": self.type_combo.currentData(),
            "target_path": target_path,
            "target_name": target_name,
            "enable_ocr": self.chk_ocr.isChecked(),
            "enable_snapshot": self.chk_snapshot.isChecked(),
            "episodes": episodes
        }

class ProjectSettingsDialog(QDialog):
    def __init__(self, project_path: str, parent=None):
        super().__init__(parent)
        self.project_path = project_path
        # Open the project DB temporarily to read/write settings
        # Note: We assume the global DB proxy is NOT currently locked by a monitoring session
        # or that Peewee handles concurrency well (WAL mode).
        # We need to switch context to this project.
        
        # Save current DB path to restore later? 
        # Actually, ProjectManagerWidget only opens settings when NOT monitoring.
        # So we can safely switch DB.
        
        # Use private connection to avoid switching global proxy
        self.db = SqliteDatabase(os.path.join(project_path, "project.db"))
        
        with self.db.bind_ctx([Project, Episode, EventLog]):
            self.project = Project.select().first()
            self.setWindowTitle(f"设置: {self.project.name}")
            self.resize(400, 450)
            self.setup_ui()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Name Section
        layout.addWidget(QLabel("项目名称:"))
        self.name_input = QLineEdit()
        self.name_input.setText(self.project.name)
        layout.addWidget(self.name_input)
        
        layout.addSpacing(10)
        
        # Cover Section
        layout.addWidget(QLabel("项目封面:"))
        
        self.cover_preview = QLabel()
        self.cover_preview.setFixedSize(220, 200)
        self.cover_preview.setAlignment(Qt.AlignCenter)
        self.cover_preview.setStyleSheet("background-color: #27272A; border-radius: 8px;")
        
        self.update_cover_preview()
        
        cover_layout = QHBoxLayout()
        cover_layout.addStretch()
        cover_layout.addWidget(self.cover_preview)
        cover_layout.addStretch()
        layout.addLayout(cover_layout)
        
        self.btn_edit_cover = QPushButton("上传/调整封面")
        self.btn_edit_cover.clicked.connect(self.edit_cover)
        layout.addWidget(self.btn_edit_cover)
        
        layout.addSpacing(20)

        # Target Path Section (Only for Executable-based projects)
        if self.project.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value]:
            layout.addWidget(QLabel("监听目标路径:"))
            path_layout = QHBoxLayout()
            self.path_input = QLineEdit()
            self.path_input.setText(self.project.target_path or "")
            self.path_input.setPlaceholderText("选择游戏/程序 EXE 路径...")
            
            self.btn_browse_path = QPushButton("浏览...")
            self.btn_browse_path.clicked.connect(self.browse_target_path)
            
            path_layout.addWidget(self.path_input)
            path_layout.addWidget(self.btn_browse_path)
            layout.addLayout(path_layout)
            
            layout.addSpacing(10)
        
        # Config Section
        layout.addWidget(QLabel("监控配置:"))
        
        self.chk_ocr = QCheckBox("启用 OCR (文字识别)")
        self.chk_ocr.setChecked(self.project.config_enable_ocr)
        self.chk_ocr.setToolTip("从截图中识别文字 (PaddleOCR)。")
        
        self.chk_snapshot = QCheckBox("启用自动快照")
        self.chk_snapshot.setChecked(self.project.config_enable_snapshot)
        self.chk_snapshot.setToolTip("定期自动截图。")
        
        # Snapshot Interval
        snap_layout = QHBoxLayout()
        snap_layout.addWidget(self.chk_snapshot)
        
        snap_layout.addSpacing(10)
        snap_layout.addWidget(QLabel("频率(秒):"))
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(10, 3600)
        self.spin_interval.setSingleStep(10)
        # Default is 60 if not set in DB (but DB model has default=60)
        current_interval = self.project.config_interval if hasattr(self.project, 'config_interval') else 60
        self.spin_interval.setValue(current_interval)
        self.spin_interval.setToolTip("自动快照的时间间隔 (秒)")
        snap_layout.addWidget(self.spin_interval)
        snap_layout.addStretch()
        
        layout.addWidget(self.chk_ocr)
        layout.addLayout(snap_layout)

        # Snapshot Format
        fmt_layout = QHBoxLayout()
        fmt_layout.addWidget(QLabel("截图格式:"))
        self.combo_format = QComboBox()
        self.combo_format.addItem("PNG (无损, 大文件)", "png")
        self.combo_format.addItem("JPG (压缩, 小文件)", "jpg")
        
        current_fmt = getattr(self.project, 'config_screenshot_format', 'png')
        idx = self.combo_format.findData(current_fmt)
        if idx >= 0: self.combo_format.setCurrentIndex(idx)
        else: self.combo_format.setCurrentIndex(0)

        fmt_layout.addWidget(self.combo_format)
        
        fmt_layout.addSpacing(10)
        fmt_layout.addWidget(QLabel("质量(JPG):"))
        self.spin_quality = QSpinBox()
        self.spin_quality.setRange(10, 100)
        self.spin_quality.setValue(getattr(self.project, 'config_screenshot_quality', 100))
        self.spin_quality.setToolTip("仅对 JPG 有效。85 左右通常是最佳平衡点。")
        fmt_layout.addWidget(self.spin_quality)
        
        fmt_layout.addStretch()
        layout.addLayout(fmt_layout)
        
        # Session Gap
        gap_layout = QHBoxLayout()
        gap_layout.addWidget(QLabel("会话间隔阈值 (分钟):"))
        self.spin_gap = QSpinBox()
        self.spin_gap.setRange(1, 1440) # 1 min to 24 hours
        
        # Load value (default 30 mins if not set)
        current_gap = 1800
        if hasattr(self.project, 'session_gap_threshold') and self.project.session_gap_threshold:
            current_gap = self.project.session_gap_threshold
            
        self.spin_gap.setValue(int(current_gap / 60))
        self.spin_gap.setToolTip("当两次事件间隔超过此时间时，视为新的游戏会话。")
        
        gap_layout.addWidget(self.spin_gap)
        gap_layout.addStretch()
        layout.addLayout(gap_layout)
        
        layout.addStretch()
        
        # Save Button
        btn_layout = QHBoxLayout()
        self.btn_save = QPushButton("保存")
        self.btn_save.clicked.connect(self.save_settings)
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_save)
        layout.addLayout(btn_layout)
        
    def update_cover_preview(self):
        display_path = self.project.cover_path
        if not display_path or not os.path.exists(display_path):
            display_path = self.project.get_latest_screenshot()
            
        if display_path and os.path.exists(display_path):
            pixmap = QPixmap(display_path)
            # Scale to fit preview
            scaled = pixmap.scaled(self.cover_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.cover_preview.setPixmap(scaled)
        else:
            self.cover_preview.setText("暂无封面")
            
    def edit_cover(self):
        # Determine initial image to load in editor
        # If we have a cover, use it. If not, maybe use latest screenshot? 
        # Or just let user browse. Let's let user browse inside the dialog, 
        # but we can pass the current one if valid.
        
        initial_path = self.project.cover_path
        if not initial_path or not os.path.exists(initial_path):
            initial_path = self.project.get_latest_screenshot()
            
        dialog = CoverEditorDialog(self, initial_path)
        if dialog.exec():
            new_path = dialog.result_path
            if new_path and os.path.exists(new_path):
                # Move to project folder
                # We want to save it permanently.
                # snapshots/<project_name>/custom_cover.png
                # Use timestamp to avoid caching issues if changed multiple times
                
                # Save to Project Folder directly
                project_dir = self.project_path
                
                ts = int(time.time())
                dest_name = f"cover_{ts}.png"
                dest_path = os.path.join(project_dir, dest_name)
                
                try:
                    shutil.copy2(new_path, dest_path)
                    
                    # Update DB immediately? Or wait for Save?
                    # Let's update DB immediately for "Apply" effect, 
                    # but maybe better to wait? 
                    # The user might Cancel the settings dialog.
                    # But the file is already created. 
                    # Let's just update the internal project object and show preview.
                    # We will save to DB in save_settings.
                    
                    # Store as relative path
                    self.project.cover_path = dest_name
                    self.update_cover_preview()
                    
                except Exception as e:
                    QMessageBox.critical(self, "错误", f"保存封面文件失败: {e}")

    def browse_target_path(self):
        start_dir = ""
        if self.path_input.text():
            start_dir = os.path.dirname(self.path_input.text())
            
        file_path, _ = QFileDialog.getOpenFileName(self, "选择目标文件", start_dir, "Executables (*.exe);;All Files (*)")
        if file_path:
            self.path_input.setText(file_path)

    def save_settings(self):
        # Save Name
        if self.name_input.text().strip():
            self.project.name = self.name_input.text().strip()

        self.project.config_enable_ocr = self.chk_ocr.isChecked()
        self.project.config_enable_snapshot = self.chk_snapshot.isChecked()
        
        # Save Interval
        if hasattr(self, 'spin_interval'):
            self.project.config_interval = self.spin_interval.value()
            
        # Save Format
        if hasattr(self, 'combo_format'):
            self.project.config_screenshot_format = self.combo_format.currentData()
        if hasattr(self, 'spin_quality'):
            self.project.config_screenshot_quality = self.spin_quality.value()
        
        # Save Path (Only if input exists)
        if hasattr(self, 'path_input') and self.path_input:
            new_path = self.path_input.text().strip()
            if new_path and new_path != (self.project.target_path or ""):
                self.project.target_path = new_path
                # Auto update target_name for window matching
                self.project.target_name = os.path.basename(new_path)

        if self.spin_gap:
            self.project.session_gap_threshold = self.spin_gap.value() * 60
            
        with self.db.bind_ctx([Project]):
            self.project.save() # This saves the cover_path too if it was modified.
        self.accept()

class ProjectCard(QFrame):
    """
    A Steam-like game card widget.
    """
    clicked = Signal(str) # Emits project_path
    double_clicked = Signal(str) # Emits project_path

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.project_id = project.id
        self.is_selected = False
        
        self.setFixedSize(220, 320)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("ProjectCard")
        
        self.setup_ui()
        self.update_style()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # Cover Image (Top 2/3)
        self.cover_label = QLabel()
        self.cover_label.setFixedHeight(200)
        self.cover_label.setAlignment(Qt.AlignCenter)
        
        # We use transparent background for label because we will draw rounded pixmap manually
        self.cover_label.setStyleSheet("background-color: transparent;")
        
        # Priority: Custom Cover -> Latest Screenshot -> Placeholder
        display_path = self.project.cover_path
        if not display_path or not os.path.exists(display_path):
            display_path = self.project.get_latest_screenshot()

        if display_path and os.path.exists(display_path):
            pixmap = QPixmap(display_path)
            rounded = self.get_rounded_pixmap(pixmap, QSize(220, 200), radius=12)
            self.cover_label.setPixmap(rounded)
        else:
            # Draw a placeholder rounded rect
            placeholder = QPixmap(220, 200)
            placeholder.fill(Qt.transparent)
            painter = QPainter(placeholder)
            painter.setRenderHint(QPainter.Antialiasing)
            
            # Fill with background color
            path = QPainterPath()
            # Round top-left and top-right only
            rect = QRectF(placeholder.rect())
            path.setFillRule(Qt.WindingFill)
            path.moveTo(rect.bottomLeft())
            path.lineTo(rect.topLeft() + QPointF(0, 12))
            path.quadTo(rect.topLeft(), rect.topLeft() + QPointF(12, 0))
            path.lineTo(rect.topRight() - QPointF(12, 0))
            path.quadTo(rect.topRight(), rect.topRight() + QPointF(0, 12))
            path.lineTo(rect.bottomRight())
            path.lineTo(rect.bottomLeft())
            path.closeSubpath()
            
            painter.fillPath(path, QColor("#18181B"))
            
            # Draw Text
            painter.setPen(QColor("#52525B"))
            painter.drawText(rect, Qt.AlignCenter, "暂无图片")
            painter.end()
            
            self.cover_label.setPixmap(placeholder)
            
        layout.addWidget(self.cover_label)
        
        # Info Section (Bottom 1/3)
        info_frame = QFrame()
        info_frame.setStyleSheet("background-color: transparent;") # Let parent bg show through
        info_layout = QVBoxLayout(info_frame)
        info_layout.setContentsMargins(12, 12, 12, 12)
        
        # Title
        title_label = QLabel(self.project.name)
        title_label.setObjectName("CardTitle")
        title_label.setStyleSheet("font-size: 16px; font-weight: bold; color: #F4F4F5;")
        title_label.setWordWrap(True)
        info_layout.addWidget(title_label)
        
        # Playtime (Watch Duration)
        watch_hours = self.project.total_duration / 3600
        
        label_text = "观看"
        if self.project.media_type == MediaType.GAME:
            label_text = "游戏时长"
            
        time_label = QLabel(f"{label_text}: {watch_hours:.1f} 小时")
        time_label.setObjectName("CardMeta")
        time_label.setStyleSheet("color: #A1A1AA; font-size: 12px;")
        info_layout.addWidget(time_label)

        # Video Duration (Content Length)
        # Only show if we have episode data
        content_seconds = self.project.content_duration
        if content_seconds > 0:
            content_hours = content_seconds / 3600
            content_label = QLabel(f"视频: {content_hours:.1f} 小时")
            content_label.setObjectName("CardMeta")
            content_label.setStyleSheet("color: #71717A; font-size: 11px;")
            info_layout.addWidget(content_label)
        
        # Last Active
        last_active = self.project.last_active.strftime("%Y-%m-%d") if self.project.last_active else "从未"
        last_label = QLabel(f"最近运行: {last_active}")
        last_label.setObjectName("CardMeta")
        last_label.setStyleSheet("color: #71717A; font-size: 11px;")
        info_layout.addWidget(last_label)
        
        info_layout.addStretch()
        layout.addWidget(info_frame)
        
    def get_rounded_pixmap(self, pixmap, size, radius=12):
        """
        Creates a rounded pixmap with specific corners rounded (Top-Left, Top-Right).
        Scales the image to cover the size (Aspect Ratio Expanding).
        """
        target = QPixmap(size)
        target.fill(Qt.transparent)
        
        painter = QPainter(target)
        painter.setRenderHint(QPainter.Antialiasing)
        
        # 1. Create Clipping Path (Top corners rounded)
        path = QPainterPath()
        rect = QRectF(target.rect())
        path.setFillRule(Qt.WindingFill)
        path.moveTo(rect.bottomLeft())
        path.lineTo(rect.topLeft() + QPointF(0, radius))
        path.quadTo(rect.topLeft(), rect.topLeft() + QPointF(radius, 0))
        path.lineTo(rect.topRight() - QPointF(radius, 0))
        path.quadTo(rect.topRight(), rect.topRight() + QPointF(0, radius))
        path.lineTo(rect.bottomRight())
        path.lineTo(rect.bottomLeft())
        path.closeSubpath()
        
        painter.setClipPath(path)
        
        # 2. Draw Scaled Image (Center Crop)
        scaled = pixmap.scaled(size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        x = (size.width() - scaled.width()) // 2
        y = (size.height() - scaled.height()) // 2
        
        painter.drawPixmap(x, y, scaled)
        painter.end()
        
        return target

    def update_style(self):
        self.setProperty("selected", self.is_selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_selected(self, selected: bool):
        self.is_selected = selected
        self.update_style()

    def mousePressEvent(self, event):
        self.clicked.emit(self.project_id)
        super().mousePressEvent(event)
        
    def mouseDoubleClickEvent(self, event):
        self.double_clicked.emit(self.project_id)
        super().mouseDoubleClickEvent(event)

class ProjectManagerWidget(QWidget):
    project_selected = Signal(str) # Emits project_path
    preview_requested = Signal(str) # Emits project_path
    project_deleted = Signal(str) # Emits project_path
    projects_updated = Signal(list) # Emits list of ProjectInfo
    
    def __init__(self):
        super().__init__()
        self.selected_project_id = None # This is now path
        self.cards = {} # project_path -> ProjectCard
        self.projects = [] # Currently displayed projects
        self.all_projects_cache = [] # All loaded projects (cache)
        
        self.setup_ui()
        self.reload_library()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        
        # Header
        header_layout = QHBoxLayout()
        header = QLabel("我的项目库")
        header.setObjectName("Header")
        
        header_layout.addWidget(header)
        header_layout.addStretch()
        
        # Buttons in Header
        self.btn_new = QPushButton("新建项目 (+)")
        self.btn_new.setProperty("class", "primary")
        self.btn_new.clicked.connect(self.create_project)
        header_layout.addWidget(self.btn_new)

        self.btn_open = QPushButton("打开项目 (📂)")
        self.btn_open.clicked.connect(self.open_existing_project)
        header_layout.addWidget(self.btn_open)
        
        layout.addLayout(header_layout)
        
        # Filter Bar
        filter_layout = QHBoxLayout()
        
        # Search
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索项目...")
        self.search_input.textChanged.connect(self.update_display)
        filter_layout.addWidget(self.search_input, 1) # Stretch factor 1
        
        # Filter Type
        self.type_combo = QComboBox()
        self.type_combo.addItem("所有类型", "All Types")
        for m in MediaType:
            self.type_combo.addItem(MEDIA_TYPE_DISPLAY.get(m, m.value), m.value)
        self.type_combo.currentIndexChanged.connect(self.update_display)
        filter_layout.addWidget(self.type_combo)
        
        # Sort
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("最近运行", "Last Played")
        self.sort_combo.addItem("时长最多", "Most Played")
        self.sort_combo.addItem("名称 (A-Z)", "Name (A-Z)")
        self.sort_combo.addItem("最新创建", "Newest")
        self.sort_combo.currentIndexChanged.connect(self.update_display)
        filter_layout.addWidget(self.sort_combo)
        
        layout.addLayout(filter_layout)
        
        # Scroll Area for Cards
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        # Style handled by QSS
        
        self.scroll_content = QWidget()
        self.scroll_layout = FlowLayout(self.scroll_content, margin=20, h_spacing=20, v_spacing=20)
        
        self.scroll_area.setWidget(self.scroll_content)
        layout.addWidget(self.scroll_area)
        
        # Bottom Action Bar
        action_bar = QHBoxLayout()
        action_bar.addStretch()
        
        self.btn_settings = QPushButton("设置 (⚙)")
        self.btn_settings.clicked.connect(self.open_settings)
        self.btn_settings.setEnabled(False)
        
        self.btn_delete = QPushButton("删除")
        self.btn_delete.setProperty("class", "danger")
        self.btn_delete.clicked.connect(self.delete_project)
        self.btn_delete.setEnabled(False)

        self.btn_launch = QPushButton("启动游戏 (🚀)")
        self.btn_launch.clicked.connect(self.launch_game)
        self.btn_launch.setEnabled(False)
        
        self.btn_start = QPushButton("开始监控 (▶)")
        self.btn_start.setProperty("class", "success")
        self.btn_start.clicked.connect(self.start_selected_project)
        self.btn_start.setEnabled(False)
        
        action_bar.addWidget(self.btn_settings)
        action_bar.addWidget(self.btn_delete)
        action_bar.addWidget(self.btn_launch)
        action_bar.addWidget(self.btn_start)
        
        layout.addLayout(action_bar)
        
    def reload_library(self):
        """
        Reloads all projects from disk/DB into cache, then updates display.
        Does NOT apply filters directly (delegates to update_display).
        """
        self.all_projects_cache = []
        
        # Load from MRU
        settings = QSettings("MySoft", "ReviewMachine")
        recent = settings.value("recent_projects", [])
        if not isinstance(recent, list): recent = []
        
        # Deduplicate and normalize paths
        unique_paths = []
        seen_paths = set()
        
        for path in recent:
            try:
                norm_path = os.path.normpath(os.path.abspath(path))
                if norm_path not in seen_paths and os.path.exists(norm_path):
                    unique_paths.append(norm_path)
                    seen_paths.add(norm_path)
            except Exception:
                continue
                
        valid_projects = []
        
        for path in unique_paths:
            try:
                # Open DB temporarily to read info
                db_proj = ProjectPackageManager.open_project(path)
                if not db_proj: continue
                
                # Convert to decoupled object
                p_info = ProjectInfo(path, db_proj)
                valid_projects.append(p_info)
                
            except Exception as e:
                print(f"Error loading project {path}: {e}")
        
        self.all_projects_cache = valid_projects
        self.update_display()

    def add_to_recent(self, project_path):
        settings = QSettings("MySoft", "ReviewMachine")
        recent = settings.value("recent_projects", [])
        if not isinstance(recent, list):
            recent = []
            
        # Normalize input path
        project_path = os.path.normpath(os.path.abspath(project_path))
            
        # Normalize existing list
        cleaned_recent = []
        seen = set()
        
        # Add new one first
        cleaned_recent.append(project_path)
        seen.add(project_path)
        
        for p in recent:
            try:
                norm_p = os.path.normpath(os.path.abspath(p))
                if norm_p not in seen:
                    cleaned_recent.append(norm_p)
                    seen.add(norm_p)
            except Exception:
                continue
            
        # Limit to 20
        cleaned_recent = cleaned_recent[:20]
        
        settings.setValue("recent_projects", cleaned_recent)

    def update_display(self):
        """
        Filters and sorts the cached projects based on UI state, then renders the cards.
        """
        # 1. Get Filter/Sort State
        search_text = self.search_input.text().strip().lower()
        
        # Type Filter: "All Types" is handled if currentData is None/Empty or specific value
        # In setup_ui: self.type_combo.addItem("所有类型", "All Types")
        # Then added real types.
        selected_type = self.type_combo.currentData()
        if selected_type == "All Types": selected_type = None
        
        # Sort Mode
        sort_mode = self.sort_combo.currentData()
        
        # 2. Filter
        filtered = []
        for p in self.all_projects_cache:
            # Search Text (Name match)
            if search_text and search_text not in p.name.lower():
                continue
                
            # Type Filter
            if selected_type and p.media_type != selected_type:
                continue
                
            filtered.append(p)
            
        # 3. Sort
        # "Last Played": Last active desc
        # "Most Played": Total duration desc
        # "Name (A-Z)": Name asc
        # "Newest": Created at desc
        
        if sort_mode == "Last Played":
            filtered.sort(key=lambda x: x.last_active or datetime.datetime.min, reverse=True)
        elif sort_mode == "Most Played":
            filtered.sort(key=lambda x: x.total_duration, reverse=True)
        elif sort_mode == "Name (A-Z)":
            filtered.sort(key=lambda x: x.name.lower())
        elif sort_mode == "Newest":
            filtered.sort(key=lambda x: x.created_at, reverse=True)
            
        self.projects = filtered
        
        # 4. Render
        
        # Clear existing items
        while self.scroll_layout.count():
            item = self.scroll_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        
        self.cards = {}
        
        if not filtered:
            # Empty State
            lbl_empty = QLabel("没有找到符合条件的项目 (._.)")
            lbl_empty.setStyleSheet("color: #71717A; font-size: 14px; margin-top: 40px;")
            lbl_empty.setAlignment(Qt.AlignCenter)
            self.scroll_layout.addWidget(lbl_empty)
        else:
            # Create Cards
            for p in filtered:
                card = ProjectCard(p)
                card.clicked.connect(self.on_card_clicked)
                card.double_clicked.connect(self.on_card_double_clicked)
                self.scroll_layout.addWidget(card)
                self.cards[p.id] = card
            
        # Emit updated list for AutoObserver (using full list or filtered? usually full list is better for observer)
        # But AutoObserver needs to know valid projects. Let's emit all valid cache.
        self.projects_updated.emit(self.all_projects_cache)

        # Restore selection
        if self.selected_project_id and self.selected_project_id in self.cards:
            self.on_card_clicked(self.selected_project_id)
        else:
            self.selected_project_id = None
            self.update_buttons()

    def on_card_clicked(self, project_id):
        if self.selected_project_id in self.cards:
            self.cards[self.selected_project_id].set_selected(False)
            
        self.selected_project_id = project_id
        if project_id in self.cards:
            self.cards[project_id].set_selected(True)
            
        self.update_buttons()

    def on_card_double_clicked(self, project_id):
        self.on_card_clicked(project_id)
        self.preview_requested.emit(project_id)

    def update_buttons(self):
        has_selection = self.selected_project_id is not None
        self.btn_settings.setEnabled(has_selection)
        self.btn_delete.setEnabled(has_selection)
        self.btn_start.setEnabled(has_selection)
        
        can_launch = False
        if has_selection and self.selected_project_id in self.cards:
            p = self.cards[self.selected_project_id].project
            # Check if game and has target path
            if p.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value]:
                if p.target_path and os.path.exists(p.target_path):
                    can_launch = True
        
        self.btn_launch.setEnabled(can_launch)

    def launch_game(self):
        if not self.selected_project_id or self.selected_project_id not in self.cards:
            return
            
        p = self.cards[self.selected_project_id].project
        if not p.target_path or not os.path.exists(p.target_path):
            QMessageBox.warning(self, "无法启动", f"找不到可执行文件:\n{p.target_path}")
            return
            
        try:
            # Use startfile for better Windows integration
            os.startfile(p.target_path)
        except Exception as e:
            QMessageBox.critical(self, "启动失败", f"无法启动游戏:\n{e}")

    def create_project(self):
        dialog = CreateProjectDialog(self)
        if dialog.exec():
            data = dialog.get_data()
            if not data['name']:
                QMessageBox.warning(self, "Error", "Project name is required!")
                return
            
            try:
                # Use ProjectPackageManager to create folder structure and DB
                project_dir = ProjectPackageManager.create_new_project(
                    parent_dir=data['parent_dir'],
                    project_name=data['name'],
                    initial_data=data
                )
                
                # Add to MRU
                self.add_to_recent(project_dir)
                
                # Refresh List
                self.reload_library()
                
                QMessageBox.information(self, "成功", f"项目已创建: {project_dir}")
                
            except Exception as e:
                QMessageBox.critical(self, "创建失败", f"无法创建项目: {e}")

    def open_existing_project(self):
        folder = QFileDialog.getExistingDirectory(self, "打开项目文件夹")
        if folder:
            # Check if valid project
            if not os.path.exists(os.path.join(folder, "project.db")):
                QMessageBox.warning(self, "无效项目", "该文件夹不是有效的点评机项目 (缺少 project.db)")
                return
                
            self.add_to_recent(folder)
            self.reload_library()

    def open_settings(self):
        if not self.selected_project_id:
            return
        dialog = ProjectSettingsDialog(self.selected_project_id, self)
        if dialog.exec():
            # Refresh to show updates
            self.reload_library()
            
    def start_selected_project(self):
        if not self.selected_project_id:
            return
        self.project_selected.emit(self.selected_project_id)

    def delete_project(self):
        if not self.selected_project_id:
            return
        
        confirm = QMessageBox.question(self, "确认", "确定要删除此项目及其所有历史记录吗？")
        if confirm == QMessageBox.Yes:
            project_path = self.selected_project_id
            try:
                # Switch to the project's DB to get its internal ID
                ProjectPackageManager.open_project(project_path)
                project = Project.select().first()
                if not project:
                    raise RuntimeError("项目数据库中不存在有效的 Project 记录")
                
                # Delete DB records and snapshots
                delete_project_completely(project.id, delete_snapshots=True)
                
                # Close DB to release file locks before removing folder
                try:
                    db_proxy.close()
                except Exception:
                    pass
                
                # Give OS some time to release file handles (especially for WAL files)
                import gc
                gc.collect()
                time.sleep(0.5)
                
                # Remove project folder from disk
                try:
                    if os.path.exists(project_path):
                        # Helper to handle read-only files (common in Windows)
                        def on_rm_error(func, path, exc):
                            import stat
                            if not os.access(path, os.W_OK):
                                os.chmod(path, stat.S_IWRITE)
                                func(path)
                            else:
                                raise exc

                        shutil.rmtree(project_path, onexc=on_rm_error)
                        
                        # Double check and retry if needed
                        if os.path.exists(project_path):
                            time.sleep(1.0)
                            shutil.rmtree(project_path, ignore_errors=True)
                            
                        # Final check
                        if os.path.exists(project_path):
                            # Try to rename it to trash if delete fails
                            try:
                                trash_path = f"{project_path}_deleted_{int(time.time())}"
                                os.rename(project_path, trash_path)
                            except Exception as e:
                                raise RuntimeError(f"文件夹被占用，无法删除。请手动删除: {project_path}") from e
                                
                except Exception as e:
                    QMessageBox.warning(self, "删除目录失败", f"数据库记录已删除，但无法删除项目文件夹：\n{e}\n\n这可能会导致无法创建同名项目。请手动检查。")
                
                # Remove from MRU
                settings = QSettings("MySoft", "ReviewMachine")
                recent = settings.value("recent_projects", [])
                if isinstance(recent, list):
                    norm_target = os.path.normpath(os.path.abspath(project_path))
                    recent = [p for p in recent if os.path.normpath(os.path.abspath(p)) != norm_target]
                    settings.setValue("recent_projects", recent)
                
                # Reset selection and refresh UI
                self.selected_project_id = None
                self.reload_library()
                self.project_deleted.emit(project_path)
            except Exception as e:
                QMessageBox.critical(self, "删除失败", f"无法删除项目：\n{e}")
