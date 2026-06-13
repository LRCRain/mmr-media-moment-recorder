from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                               QSlider, QTextEdit, QScrollArea, QFrame, QSplitter, QPushButton, QMessageBox,
                               QComboBox, QLineEdit, QCheckBox, QListWidget, QListWidgetItem, QMenu,
                               QDialog, QFormLayout, QDialogButtonBox, QInputDialog, QFileDialog, QToolButton)
from PySide6.QtCore import Qt, Slot, Signal, QPoint, QPointF, QTimer
from PySide6.QtGui import QPixmap, QImage, QPainter, QPen, QBrush, QColor, QMouseEvent
from src.core.database import Project, Episode, EventLog, db, EventType, update_project_stats
from src.core.data_models import MediaType
from src.ui.styles.theme import Theme
from src.services.player_controller import PlayerController
import os
import math
import win32gui
from datetime import datetime, timedelta
from contextlib import nullcontext

class EpisodeSettingsDialog(QDialog):
    def __init__(self, episode_id: int, parent=None, database=None):
        super().__init__(parent)
        self.episode_id = episode_id
        self.database = database
        
        ctx = self.database.bind_ctx([Episode]) if self.database else nullcontext()
        with ctx:
            self.episode = Episode.get_by_id(episode_id)
            
        self.setWindowTitle("剧集设置")
        self.setMinimumWidth(400)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.txt_title = QLineEdit(self.episode.title)
        self.txt_filename = QLineEdit(self.episode.filename)
        self.txt_filename.setPlaceholderText("用于自动匹配窗口标题的关键词")
        self.txt_path = QLineEdit(self.episode.file_path)
        
        btn_browse = QPushButton("浏览...")
        btn_browse.clicked.connect(self.browse_file)
        path_layout = QHBoxLayout()
        path_layout.addWidget(self.txt_path)
        path_layout.addWidget(btn_browse)

        form.addRow("显示标题:", self.txt_title)
        form.addRow("匹配关键词:", self.txt_filename)
        form.addRow("文件路径:", path_layout)
        
        layout.addLayout(form)
        
        info_label = QLabel("提示: '匹配关键词' 用于自动识别当前播放的剧集。\n如果窗口标题包含此关键词，系统将自动切换到该集。")
        info_label.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 12px;")
        info_label.setWordWrap(True)
        layout.addWidget(info_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "选择文件", self.txt_path.text(), "Video Files (*.mp4 *.mkv *.avi);;All Files (*)")
        if file_path:
            self.txt_path.setText(file_path)
            if not self.txt_filename.text():
                self.txt_filename.setText(os.path.basename(file_path))

    def save_changes(self):
        try:
            ctx = self.database.bind_ctx([Episode]) if self.database else nullcontext()
            with ctx:
                query = Episode.update(
                    title=self.txt_title.text().strip(),
                    filename=self.txt_filename.text().strip(),
                    file_path=self.txt_path.text().strip()
                ).where(Episode.id == self.episode_id)
                query.execute()
            return True
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))
            return False

class ClickableLabel(QLabel):
    clicked = Signal(int)
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(event.modifiers().value)
        super().mousePressEvent(event)

class ThumbnailTooltip(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        
        self.label = QLabel()
        self.label.setStyleSheet("border: 2px solid white; border-radius: 4px; background-color: black;")
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)
        
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(10)
        shadow.setColor(QColor(0, 0, 0, 150))
        shadow.setOffset(0, 2)
        self.label.setGraphicsEffect(shadow)
        
        self.hide()

    def show_preview(self, pos: QPoint, img_path: str):
        if not img_path or not os.path.exists(img_path):
            self.hide()
            return
            
        pixmap = QPixmap(img_path)
        if pixmap.isNull():
            self.hide()
            return
            
        scaled = pixmap.scaledToWidth(160, Qt.SmoothTransformation)
        self.label.setPixmap(scaled)
        
        w = scaled.width() + 4
        h = scaled.height() + 4
        x = pos.x() - w // 2
        y = pos.y() - h - 10
        
        self.move(x, y)
        self.show()

class TimelineWidget(QWidget):
    eventSelected = Signal(int)
    eventDoubleClicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.events = []
        self.current_index = -1
        self.setFixedHeight(80)
        self.setMouseTracking(True)
        self.hover_index = -1
        
        self.tooltip = ThumbnailTooltip(self)
        self.setObjectName("TimelineWidget")

        self.zoom_level = 1.0
        self.scroll_offset = 0.0
        self.is_panning = False
        self.last_mouse_x = 0
        self.setFocusPolicy(Qt.StrongFocus)
        self.layout_mode = "TIMESTAMP"
        self.segments = []
        self.fixed_start_time = None
        self.playback_pos = -1.0
        self.axis_max = 1.0

    def set_playback_pos(self, seconds):
        self.playback_pos = seconds
        self.update()

    def set_events(self, events, total_duration=None, layout_mode="TIMESTAMP", segments=None, reset_view=True, fixed_min=None, fixed_max=None):
        self.events = events
        self.layout_mode = layout_mode
        self.segments = segments or []
        self.fixed_start_time = fixed_min
        
        self.axis_max = 1.0
        
        if self.layout_mode == "CUMULATIVE":
             if self.segments:
                 self.axis_max = self.segments[-1]['end']
             else:
                 self.axis_max = 1.0
        elif self.layout_mode == "PROGRESS":
            if fixed_max is not None and fixed_max > 0:
                self.axis_max = fixed_max
            else:
                max_current = max((e.progress_current for e in self.events if e.progress_current), default=0)
                max_total = max((e.progress_total for e in self.events if e.progress_total), default=0)
                if total_duration and total_duration > 0:
                    self.axis_max = max(total_duration, max_current)
                else:
                    self.axis_max = max(max_total, max_current) if max_total > 0 else max_current
            if self.axis_max == 0: self.axis_max = 1
        else:
            if fixed_max is not None and fixed_max > 0:
                self.axis_max = fixed_max
                if self.fixed_start_time is None and self.events:
                     self.fixed_start_time = self.events[0].timestamp
            else:
                if len(self.events) > 1:
                    start_time = self.events[0].timestamp
                    end_time = self.events[-1].timestamp
                    self.axis_max = (end_time - start_time).total_seconds() * 1.05
                else:
                    self.axis_max = 0
        
        if reset_view:
            self.zoom_level = 1.0
            self.scroll_offset = 0.0
        self.update()

    def _get_visual_indices(self):
        indices = list(range(len(self.events)))
        if self.layout_mode == "CUMULATIVE":
            indices.sort(key=lambda i: getattr(self.events[i], '_visual_pos', 0))
        elif self.layout_mode == "PROGRESS":
            indices.sort(key=lambda i: self.events[i].progress_current if self.events[i].progress_current else 0)
        return indices

    def set_current_index(self, index):
        self.current_index = index
        self.center_on_event(index)
        self.update()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        modifiers = event.modifiers()
        
        if modifiers & Qt.ControlModifier:
            old_zoom = self.zoom_level
            zoom_factor = 1.2 if delta > 0 else 0.8
            self.zoom_level = max(1.0, min(100.0, self.zoom_level * zoom_factor))
            
            mouse_x = event.position().x()
            content_x_at_mouse = mouse_x + self.scroll_offset
            
            if old_zoom != self.zoom_level:
                unzoomed_x = content_x_at_mouse / old_zoom
                new_content_x = unzoomed_x * self.zoom_level
                self.scroll_offset = max(0, new_content_x - mouse_x)
        else:
            self.scroll_offset = max(0, self.scroll_offset - delta)
            
        virtual_width = self.width() * self.zoom_level
        max_scroll = max(0, virtual_width - self.width())
        self.scroll_offset = min(self.scroll_offset, max_scroll)
        self.update()

    def _get_event_visual_x(self, index):
        if not self.events or index < 0 or index >= len(self.events): return -1
        width = self.width()
        margin = 20
        available_width = (width * self.zoom_level) - 2 * margin
        evt = self.events[index]
        pos_x = margin
        
        if self.layout_mode == "CUMULATIVE":
            pos = getattr(evt, '_visual_pos', 0)
            pos_x = margin + (pos / self.axis_max) * available_width
        elif self.layout_mode == "PROGRESS":
            p = evt.progress_current if evt.progress_current else 0
            pos_x = margin + (p / self.axis_max) * available_width
        else:
            start_time = self.fixed_start_time if self.fixed_start_time else self.events[0].timestamp
            if self.axis_max > 0:
                evt_time = (evt.timestamp - start_time).total_seconds()
                pos_x = margin + (evt_time / self.axis_max) * available_width
        return pos_x

    def mouseMoveEvent(self, event: QMouseEvent):
        if self.is_panning:
            delta = event.position().x() - self.last_mouse_x
            self.last_mouse_x = event.position().x()
            self.scroll_offset = max(0, self.scroll_offset - delta)
            virtual_width = self.width() * self.zoom_level
            max_scroll = max(0, virtual_width - self.width())
            self.scroll_offset = min(self.scroll_offset, max_scroll)
            self.update()
            return
            
        if event.buttons() & Qt.LeftButton:
            self._handle_click_or_drag(event)
        else:
            click_x = event.position().x()
            idx = self._get_closest_index_at(click_x)
            new_hover = -1
            if idx != -1:
                virtual_x = self._get_event_visual_x(idx)
                if abs(virtual_x - self.scroll_offset - click_x) < 10:
                    new_hover = idx
            
            if new_hover != self.hover_index:
                self.hover_index = new_hover
                self.update()
                if self.hover_index != -1:
                    evt = self.events[self.hover_index]
                    if evt.screenshot_path:
                        virtual_x = self._get_event_visual_x(self.hover_index)
                        screen_x = virtual_x - self.scroll_offset
                        global_pos = self.mapToGlobal(QPoint(int(screen_x), self.height() // 2))
                        self.tooltip.show_preview(global_pos, evt.screenshot_path)
                    else:
                        self.tooltip.hide()
                else:
                    self.tooltip.hide()
        super().mouseMoveEvent(event)
        
    def leaveEvent(self, event):
        if self.hover_index != -1:
            self.hover_index = -1
            self.tooltip.hide()
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MiddleButton:
            self.is_panning = True
            self.last_mouse_x = event.position().x()
            self.setCursor(Qt.ClosedHandCursor)
        elif event.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
            self._handle_click_or_drag(event)
            
    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.MiddleButton:
            self.is_panning = False
            self.setCursor(Qt.ArrowCursor)
            
    def center_on_event(self, index):
        if not self.events or index < 0 or index >= len(self.events): return
        width = self.width()
        virtual_width = width * self.zoom_level
        target_x = self._get_event_visual_x(index)
        desired_offset = target_x - (width / 2)
        max_scroll = max(0, virtual_width - width)
        self.scroll_offset = max(0, min(desired_offset, max_scroll))
        self.update()
            
    def _get_closest_index_at(self, click_x):
        if not self.events: return -1
        virtual_click_x = click_x + self.scroll_offset
        closest_index = -1
        min_dist = float('inf')
        
        # Simplify by iterating all (optimization possible but not needed for small n)
        for i in range(len(self.events)):
            pos_x = self._get_event_visual_x(i)
            dist = abs(pos_x - virtual_click_x)
            if dist < min_dist:
                min_dist = dist
                closest_index = i
        return closest_index

    def _handle_click_or_drag(self, event):
        idx = self._get_closest_index_at(event.position().x())
        if idx != -1:
            self.eventSelected.emit(idx)

    def _is_important_event(self, evt) -> bool:
        try:
            if evt is None:
                return False
            if evt.user_comment and evt.user_comment.strip():
                return True
            return evt.event_type in [EventType.HIGHLIGHT, EventType.LOWLIGHT, EventType.BORED]
        except Exception:
            return False

    def _find_next_important_index(self, direction: int) -> int:
        if not self.events:
            return -1
        visual_indices = self._get_visual_indices()
        if not visual_indices:
            return -1

        start_pos = -1
        if self.current_index in visual_indices:
            try:
                start_pos = visual_indices.index(self.current_index)
            except ValueError:
                start_pos = -1

        if direction > 0:
            scan_range = range(start_pos + 1, len(visual_indices))
        else:
            scan_range = range(start_pos - 1, -1, -1)

        for pos in scan_range:
            idx = visual_indices[pos]
            if 0 <= idx < len(self.events) and self._is_important_event(self.events[idx]):
                return idx

        return -1

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            idx = self._get_closest_index_at(event.position().x())
            if idx != -1:
                self.eventDoubleClicked.emit(idx)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width = self.width()
        center_y = self.height() // 2
        virtual_width = width * self.zoom_level
        margin = 20
        available_width = virtual_width - 2 * margin
        
        painter.fillRect(self.rect(), Theme.color(Theme.BACKGROUND))
        if not self.events:
            painter.setPen(Theme.color(Theme.TEXT_MUTED))
            painter.drawText(self.rect(), Qt.AlignCenter, "No events to display")
            return

        painter.save()
        painter.translate(-self.scroll_offset, 0)
        painter.setPen(QPen(Theme.color(Theme.BORDER), 2))
        
        if self.layout_mode == "CUMULATIVE":
            for seg in self.segments:
                x1 = margin + (seg['start'] / self.axis_max) * available_width
                x2 = margin + (seg['end'] / self.axis_max) * available_width
                painter.drawLine(int(x1), center_y, int(x2), center_y)
                
                # Draw Labels
                painter.save()
                font = painter.font()
                font.setPointSize(8)
                painter.setFont(font)
                painter.setPen(Theme.color(Theme.TEXT_MUTED))
                
                # Start Label (Date/Time)
                show_start_label = True
                
                # End Label (Time only usually)
                show_end_label = True
                
                # Check for overlap
                # Only if we have both labels
                if 'label_start' in seg and 'label_end' in seg:
                    fm = painter.fontMetrics()
                    w1 = fm.horizontalAdvance(seg['label_start'])
                    w2 = fm.horizontalAdvance(seg['label_end'])
                    
                    # Available space
                    space = x2 - x1
                    
                    # If space is too tight (less than sum of widths + padding)
                    if space < (w1 + w2 + 10):
                        # Prioritize Start Label if space allows at least one
                        # Or hide End label
                        show_end_label = False
                        
                        # If even start label doesn't fit?
                        # Let's just clip it or let painter handle it.
                        # But user complained about overlap.
                        # Actually, overlap usually happens between DIFFERENT segments if they are close.
                        # But user said "shrink" (zoom out), so segments become small.
                        
                # Draw Start Label
                if show_start_label and 'label_start' in seg:
                     painter.drawText(int(x1), center_y + 25, seg['label_start'])
                
                # Draw End Label
                if show_end_label and 'label_end' in seg:
                     fm = painter.fontMetrics()
                     tw = fm.horizontalAdvance(seg['label_end'])
                     painter.drawText(int(x2) - tw, center_y + 25, seg['label_end'])
                
                painter.restore()
        else:
            painter.drawLine(margin, center_y, int(virtual_width - margin), center_y)
        
        visible_min = self.scroll_offset - 50
        visible_max = self.scroll_offset + width + 50
        
        dynamic_scale = 1.0
        if self.axis_max > 0:
             # Basic scaling based on zoom
             dynamic_scale = max(0.5, min(3.0, self.zoom_level * 0.5 + 0.5))
        
        for i, evt in enumerate(self.events):
            pos_x = self._get_event_visual_x(i)
            self._draw_marker(painter, i, evt, pos_x, center_y, visible_min, visible_max, dynamic_scale)
            
        painter.restore()
        if self.zoom_level > 1.0:
            painter.setPen(Theme.color(Theme.TEXT_MUTED))
            painter.drawText(10, self.height() - 5, f"Zoom: {self.zoom_level:.1f}x")

    def _draw_marker(self, painter, i, evt, pos_x, center_y, visible_min, visible_max, scale=1.0):
        if not (visible_min <= pos_x <= visible_max): return
        
        color = Theme.color(Theme.TEXT_MUTED)
        base_radius = 1.0  # Reduced from 1.5 to match line width (approx 2px)
        is_special = False

        if evt.event_type == EventType.HIGHLIGHT:
            color = Theme.color(Theme.EVENT_HIGHLIGHT)
            base_radius = 2.5
            is_special = True
        elif evt.event_type == EventType.LOWLIGHT:
            color = Theme.color(Theme.EVENT_LOWLIGHT)
            base_radius = 2.5
            is_special = True
        elif evt.event_type == EventType.BORED:
            color = Theme.color(Theme.EVENT_BORED)
            base_radius = 2.5
            is_special = True
            
        radius = base_radius * scale
        has_comment = bool(evt.user_comment and evt.user_comment.strip())
        
        # Draw logic
        if not is_special and not has_comment:
            pen = QPen(color, 2.0)
            pen.setCapStyle(Qt.FlatCap)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawLine(QPointF(pos_x - 0.5, float(center_y)), QPointF(pos_x + 0.5, float(center_y)))
            if i == self.current_index:
                painter.setPen(QPen(Theme.color(Theme.TEXT_MAIN), 1.5))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(QPointF(pos_x, float(center_y)), 4.0, 4.0)
        else:
            # Special events or comments - keep distinct style
            stroke_width = max(1.0, 1.5 * scale)
            painter.setPen(QPen(color, stroke_width))
            
            if has_comment or not is_special:
                painter.setBrush(QBrush(color))
            else:
                # Special events without comment can be hollow or solid? 
                # Original was hollow for no comment.
                painter.setBrush(QBrush(Theme.color(Theme.BACKGROUND)))

            if i == self.current_index:
                painter.setPen(QPen(Theme.color(Theme.TEXT_MAIN), stroke_width))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(QPointF(pos_x, float(center_y)), radius + 2.5 * scale, radius + 2.5 * scale)
                painter.setPen(QPen(color, stroke_width))
                if has_comment: painter.setBrush(QBrush(color))
                else: painter.setBrush(QBrush(Theme.color(Theme.BACKGROUND)))
            
            painter.drawEllipse(QPointF(pos_x, float(center_y)), radius, radius)

        # Hover effect (draw on top)
        if i == self.hover_index:
             # Hover should be visible even for small dots
             hover_radius = radius + (2.0 if is_special else 1.5)
             painter.setPen(QPen(color, 1.0))
             painter.setBrush(Qt.NoBrush)
             painter.drawEllipse(QPointF(pos_x, float(center_y)), hover_radius, hover_radius)

    def keyPressEvent(self, event):
        if not self.events or self.current_index < 0:
            super().keyPressEvent(event)
            return
        key = event.key()
        modifiers = event.modifiers()
        if (modifiers & Qt.ControlModifier) and key in (Qt.Key_Left, Qt.Key_Right):
            direction = -1 if key == Qt.Key_Left else 1
            idx = self._find_next_important_index(direction)
            if idx != -1 and idx != self.current_index:
                self.eventSelected.emit(idx)
            return

        visual_indices = self._get_visual_indices()
        try:
            current_visual_pos = visual_indices.index(self.current_index)
        except ValueError:
            current_visual_pos = 0
            
        new_visual_pos = current_visual_pos
        if key == Qt.Key_Left:
            new_visual_pos = max(0, current_visual_pos - 1)
        elif key == Qt.Key_Right:
            new_visual_pos = min(len(visual_indices) - 1, current_visual_pos + 1)
        else:
            super().keyPressEvent(event)
            return
            
        new_index = visual_indices[new_visual_pos]
        if new_index != self.current_index:
            self.eventSelected.emit(new_index)

class ReviewDashboard(QWidget):
    def __init__(self, project_path: str, private_db=None):
        super().__init__()
        self.project_id = project_path
        self.private_db = private_db
        self.events = []
        self.all_events = []
        self.episodes = []
        self.current_event_index = -1
        self.current_episode_id = None
        
        with self.db_context([Project]):
            self.project = Project.select().first()
        self.db_id = self.project.id
        
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.save_comment_auto)
        self.is_loading_data = False
        
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.timeout.connect(lambda: self.apply_filter(reset_view=False))
        
        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(self.sync_with_potplayer)
        self.last_synced_time = -1.0

        self.filter_include_comments = False
        self.filter_selected_types = set()
        self.stat_label_base_styles = {}
        
        self.setup_ui()
        self.load_episodes()
        if len(self.episodes) <= 1:
            self.toggle_sidebar(False)
        self.load_data()

    def db_context(self, models=None):
        if self.private_db:
            if models is None: models = [Project, Episode, EventLog]
            return self.private_db.bind_ctx(models)
        return nullcontext()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        info_layout = QHBoxLayout()
        self.lbl_title = QLabel(f"项目: {self.project.name} ({self.project.media_type})")
        self.lbl_title.setProperty("role", "subheading")
        info_layout.addWidget(self.lbl_title)
        info_layout.addStretch()
        layout.addLayout(info_layout)
        
        self.main_splitter = QSplitter(Qt.Horizontal)
        
        # Sidebar
        self.sidebar_widget = QWidget()
        sidebar_layout = QVBoxLayout(self.sidebar_widget)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        
        header_layout = QHBoxLayout()
        self.btn_toggle_sidebar = QToolButton()
        self.btn_toggle_sidebar.setArrowType(Qt.DownArrow)
        self.btn_toggle_sidebar.setStyleSheet("border: none; background: transparent;")
        self.btn_toggle_sidebar.clicked.connect(lambda: self.toggle_sidebar())
        self.lbl_sidebar_title = QLabel("剧集列表")
        self.lbl_sidebar_title.setStyleSheet("font-weight: bold;")
        header_layout.addWidget(self.btn_toggle_sidebar)
        header_layout.addWidget(self.lbl_sidebar_title)
        header_layout.addStretch()
        sidebar_layout.addLayout(header_layout)

        self.sidebar_content = QWidget()
        content_layout = QVBoxLayout(self.sidebar_content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        self.list_episodes = QListWidget()
        self.list_episodes.setWordWrap(True)
        self.list_episodes.itemClicked.connect(self.on_episode_selected)
        self.list_episodes.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_episodes.customContextMenuRequested.connect(self.show_episode_menu)
        content_layout.addWidget(self.list_episodes)
        
        side_btns = QHBoxLayout()
        self.btn_add_ep = QPushButton("+")
        self.btn_add_ep.clicked.connect(self.add_episode)
        self.btn_ep_settings = QPushButton("⚙")
        self.btn_ep_settings.clicked.connect(self.open_ep_settings)
        side_btns.addWidget(self.btn_add_ep)
        side_btns.addStretch()
        side_btns.addWidget(self.btn_ep_settings)
        content_layout.addLayout(side_btns)
        
        sidebar_layout.addWidget(self.sidebar_content, 1)
        sidebar_layout.addStretch()
        self.main_splitter.addWidget(self.sidebar_widget)
        
        if self.project.media_type != MediaType.VIDEO.value:
            self.sidebar_widget.hide()
            
        # Main Content
        content_widget = QWidget()
        content_layout = QVBoxLayout(content_widget)
        content_layout.setContentsMargins(0, 0, 0, 0)
        
        inner_splitter = QSplitter(Qt.Horizontal)
        
        search_layout = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("🔍 搜索笔记...")
        self.txt_search.textChanged.connect(self.on_search_text_changed)
        self.txt_search.setFocusPolicy(Qt.ClickFocus)
        
        search_layout.addWidget(self.txt_search, 1)
        search_layout.addStretch()
        content_layout.addLayout(search_layout)
        
        self.image_container = QLabel("未选择快照")
        self.image_container.setAlignment(Qt.AlignCenter)
        self.image_container.setMinimumSize(400, 300)
        inner_splitter.addWidget(self.image_container)
        
        details_widget = QWidget()
        details_layout = QVBoxLayout(details_widget)
        
        details_layout.addWidget(QLabel("事件详情:"))
        self.txt_details = QTextEdit()
        self.txt_details.setReadOnly(True)
        self.txt_details.setMaximumHeight(100)
        details_layout.addWidget(self.txt_details)
        
        details_layout.addWidget(QLabel("识别文本 (OCR):"))
        self.txt_ocr = QTextEdit()
        self.txt_ocr.setReadOnly(True)
        self.txt_ocr.setMaximumHeight(80)
        details_layout.addWidget(self.txt_ocr)
        
        details_layout.addWidget(QLabel("用户笔记:"))
        self.txt_comment = QTextEdit()
        self.txt_comment.setPlaceholderText("在此输入笔记...")
        self.txt_comment.textChanged.connect(self.on_comment_changed)
        details_layout.addWidget(self.txt_comment)

        action_layout = QHBoxLayout()
        self.btn_jump = QPushButton("▶ 跳转进度 (PotPlayer)")
        self.btn_jump.clicked.connect(self.jump_to_video)
        self.btn_jump.setEnabled(False)
        
        self.combo_edit_type = QComboBox()
        self.combo_edit_type.addItem("高光", EventType.HIGHLIGHT.value)
        self.combo_edit_type.addItem("低谷", EventType.LOWLIGHT.value)
        self.combo_edit_type.addItem("无聊", EventType.BORED.value)
        self.combo_edit_type.addItem("快照", EventType.SNAPSHOT.value)
        self.combo_edit_type.currentIndexChanged.connect(self.on_event_type_changed)
        
        self.btn_delete = QPushButton("🗑 删除")
        self.btn_delete.setStyleSheet("background-color: #d32f2f; color: white;")
        self.btn_delete.clicked.connect(self.delete_current_event)
        
        if self.project.media_type not in [MediaType.VIDEO.value, MediaType.WEB_VIDEO.value, MediaType.GAME.value, MediaType.NOVEL_PC.value]:
            self.btn_jump.setVisible(False)
            
        action_layout.addWidget(self.btn_jump)
        action_layout.addStretch()
        action_layout.addWidget(QLabel("Type:"))
        action_layout.addWidget(self.combo_edit_type)
        action_layout.addWidget(self.btn_delete)
        details_layout.addLayout(action_layout)

        if self.project.media_type == MediaType.VIDEO.value:
            self.chk_sync = QCheckBox("🔄 跟随 PotPlayer 播放进度")
            self.chk_sync.toggled.connect(self.on_sync_toggled)
            details_layout.addWidget(self.chk_sync)

        # Stats
        stats_group = QWidget()
        stats_group_layout = QHBoxLayout(stats_group)
        self.stat_labels = {}
        stat_configs = [
            ("comments", "📝 笔记", Theme.TEXT_MUTED),
            (EventType.HIGHLIGHT.value, "✨ 高光", Theme.EVENT_HIGHLIGHT),
            (EventType.LOWLIGHT.value, "📉 低谷", Theme.EVENT_LOWLIGHT),
            (EventType.BORED.value, "💤 无聊", Theme.EVENT_BORED),
        ]
        for key, text, color in stat_configs:
            lbl = ClickableLabel(f"{text}: 0")
            base_style = f"color: {color}; font-size: 13px;"
            self.stat_label_base_styles[key] = base_style
            lbl.setStyleSheet(base_style)
            lbl.clicked.connect(lambda mods, k=key: self.set_filter_by_type(k, mods))
            stats_group_layout.addWidget(lbl)
            self.stat_labels[key] = lbl
        stats_group_layout.addStretch()
        details_layout.addWidget(stats_group)
        self._update_filter_label_styles()
        
        inner_splitter.addWidget(details_widget)
        inner_splitter.setStretchFactor(0, 3)
        inner_splitter.setStretchFactor(1, 2)
        content_layout.addWidget(inner_splitter)
        
        timeline_layout = QVBoxLayout()
        timeline_header = QHBoxLayout()
        timeline_header.addWidget(QLabel("Timeline:"))
        self.lbl_timestamp = QLabel("00:00:00")
        timeline_header.addWidget(self.lbl_timestamp)
        timeline_header.addStretch()
        self.timeline = TimelineWidget()
        self.timeline.eventSelected.connect(self.on_timeline_selected)
        self.timeline.eventDoubleClicked.connect(self.on_timeline_double_clicked)
        timeline_layout.addLayout(timeline_header)
        timeline_layout.addWidget(self.timeline)
        self.timeline.setFocus(Qt.OtherFocusReason)
        
        self.main_splitter.addWidget(content_widget)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 5)
        layout.addWidget(self.main_splitter)
        layout.addLayout(timeline_layout)

    def toggle_sidebar(self, expand=None):
        if expand is None:
            expand = not self.sidebar_content.isVisible()
        self.sidebar_content.setVisible(expand)
        if expand:
            self.btn_toggle_sidebar.setArrowType(Qt.DownArrow)
            self.sidebar_widget.setMaximumWidth(16777215)
            self.lbl_sidebar_title.show()
            sizes = self.main_splitter.sizes()
            if sizes and sizes[0] < 150:
                self.main_splitter.setSizes([max(300, int(sum(sizes)*0.25)), sum(sizes)-max(300, int(sum(sizes)*0.25))])
        else:
            self.btn_toggle_sidebar.setArrowType(Qt.RightArrow)
            self.sidebar_widget.setMaximumWidth(36)
            self.lbl_sidebar_title.hide()

    def load_episodes(self):
        self.list_episodes.clear()
        with self.db_context([Episode]):
            self.episodes = list(Episode.select().where(Episode.project == self.db_id).order_by(Episode.order))
        
        if not self.episodes and self.project.media_type == MediaType.VIDEO.value:
            ep_path = self.project.target_path if self.project.target_path else "Unknown Path"
            ep_name = os.path.basename(ep_path) if self.project.target_path else "Default Episode"
            try:
                with self.db_context([Episode]):
                    ep = Episode.create(project=self.db_id, file_path=ep_path, filename=ep_name, title=ep_name, order=1)
                self.episodes = [ep]
            except: pass
            
        for ep in self.episodes:
            item = QListWidgetItem(f"{ep.order}. {ep.title}")
            item.setData(Qt.UserRole, ep.id)
            self.list_episodes.addItem(item)
            
        if self.episodes and self.current_episode_id is None:
            self.current_episode_id = self.episodes[0].id
            self.list_episodes.setCurrentRow(0)

    def on_episode_selected(self, item):
        ep_id = item.data(Qt.UserRole)
        if ep_id != self.current_episode_id:
            self.current_episode_id = ep_id
            self.load_data()

    def add_episode(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "添加集数", "", "Video Files (*.mp4 *.mkv *.avi);;All Files (*)")
        if file_path:
            filename = os.path.basename(file_path)
            with self.db_context([Episode]):
                Episode.create(project=self.db_id, file_path=file_path, filename=filename, title=filename, order=len(self.episodes)+1)
            self.load_episodes()
            if len(self.episodes) > 1: self.toggle_sidebar(True)

    def show_episode_menu(self, pos):
        item = self.list_episodes.itemAt(pos)
        if not item: return
        ep_id = item.data(Qt.UserRole)
        menu = QMenu()
        rename = menu.addAction("重命名")
        delete = menu.addAction("删除")
        action = menu.exec(self.list_episodes.mapToGlobal(pos))
        
        if action == rename:
            new_name, ok = QInputDialog.getText(self, "重命名", "新标题:", text=item.text())
            if ok:
                with self.db_context([Episode]):
                    Episode.update(title=new_name.strip()).where(Episode.id == ep_id).execute()
                self.load_episodes()
        elif action == delete:
            if QMessageBox.question(self, "确认", "删除此集及记录？") == QMessageBox.Yes:
                with self.db_context([Episode]):
                    Episode.delete_by_id(ep_id)
                self.load_episodes()
                self.current_episode_id = None
                self.load_data()

    def open_ep_settings(self):
        if self.current_episode_id:
            if EpisodeSettingsDialog(self.current_episode_id, self, self.private_db).exec() == QDialog.Accepted:
                self.load_episodes()

    def _process_game_sessions(self, events):
        if not events: return [], 0
        sessions = []
        last_evt = None
        SESSION_GAP = self.project.session_gap_threshold or 1800
        
        for evt in events:
            is_new = False
            if last_evt is None: is_new = True
            elif (evt.timestamp - last_evt.timestamp).total_seconds() > SESSION_GAP: is_new = True
            
            if is_new:
                sessions.append({'start': evt, 'end': evt, 'events': [evt], 'vstart': 0})
            else:
                sessions[-1]['events'].append(evt)
                sessions[-1]['end'] = evt
            last_evt = evt
            
        cumulative = 0
        segments = []
        for sess in sessions:
            max_prog = max((e.progress_current for e in sess['events'] if e.progress_current), default=0)
            duration = max(max_prog, (sess['end'].timestamp - sess['start'].timestamp).total_seconds())
            if duration < 60: duration = 60
            
            start_ts = sess['start'].timestamp
            last_v = -1
            for e in sess['events']:
                td = (e.timestamp - start_ts).total_seconds()
                rel = max(e.progress_current, td) if e.progress_current else td
                if last_v >= 0: rel = max(rel, last_v)
                last_v = rel
                e._visual_pos = cumulative + rel
            
            actual_dur = last_v if last_v > 0 else duration
            duration = max(duration, actual_dur)
            segments.append({
                'start': cumulative, 'end': cumulative + duration,
                'label_start': sess['start'].timestamp.strftime("%m/%d %H:%M"),
                'label_end': sess['end'].timestamp.strftime("%H:%M")
            })
            cumulative += duration + 30
        return segments, cumulative

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if Qt.Key_1 <= key <= Qt.Key_5:
            if key == Qt.Key_1:
                self.filter_include_comments = False
                self.filter_selected_types = set()
                self._update_filter_label_styles()
                self.apply_filter(reset_view=True)
                return
            elif key == Qt.Key_2:
                self.set_filter_by_type("comments", modifiers.value); return
            elif key == Qt.Key_3:
                self.set_filter_by_type(EventType.HIGHLIGHT.value, modifiers.value); return
            elif key == Qt.Key_4:
                self.set_filter_by_type(EventType.LOWLIGHT.value, modifiers.value); return
            elif key == Qt.Key_5:
                self.set_filter_by_type(EventType.BORED.value, modifiers.value); return
        super().keyPressEvent(event)

    def _update_filter_label_styles(self):
        for key, lbl in self.stat_labels.items():
            base_style = self.stat_label_base_styles.get(key, "")
            is_active = False
            if key == "comments":
                is_active = bool(self.filter_include_comments)
            else:
                is_active = key in self.filter_selected_types
            weight = "font-weight: bold;" if is_active else "font-weight: normal;"
            lbl.setStyleSheet(f"{base_style} {weight}")

    def set_filter_by_type(self, filter_key, modifiers=0):
        is_ctrl = bool(modifiers & Qt.ControlModifier.value)

        if is_ctrl:
            if filter_key == "comments":
                only = self.filter_include_comments and not self.filter_selected_types
                if only:
                    self.filter_include_comments = False
                    self.filter_selected_types = set()
                else:
                    self.filter_include_comments = True
                    self.filter_selected_types = set()
            else:
                only = (filter_key in self.filter_selected_types) and (len(self.filter_selected_types) == 1) and (not self.filter_include_comments)
                if only:
                    self.filter_include_comments = False
                    self.filter_selected_types = set()
                else:
                    self.filter_include_comments = False
                    self.filter_selected_types = {filter_key}
        else:
            if filter_key == "comments":
                self.filter_include_comments = not self.filter_include_comments
            else:
                if filter_key in self.filter_selected_types:
                    self.filter_selected_types.remove(filter_key)
                else:
                    self.filter_selected_types.add(filter_key)

        self._update_filter_label_styles()
        self.apply_filter(reset_view=True)

    def refresh_timeline(self, reset_view=True):
        mode = "TIMESTAMP"
        segments = []
        if self.project.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value, MediaType.NOVEL_MOBILE.value]:
            mode = "CUMULATIVE"
            segments, _ = self._process_game_sessions(self.events)
        elif self.project.media_type == MediaType.VIDEO.value:
            mode = "PROGRESS"
        self.timeline.set_events(self.events, total_duration=self.project.total_duration, layout_mode=mode, segments=segments, reset_view=reset_view)

    def load_data(self):
        with self.db_context([EventLog]):
            query = EventLog.select().where(EventLog.project == self.db_id)
            if self.current_episode_id:
                query = query.where(EventLog.episode == self.current_episode_id)
            self.all_events = list(query.order_by(EventLog.timestamp))
        self.update_statistics()
        self.apply_filter(reset_view=True)

    def apply_filter(self, reset_view=True, selection_mode="first"):
        filtered = self.all_events
        selected_types = set(self.filter_selected_types) if self.filter_selected_types else set()
        include_comments = bool(self.filter_include_comments)
        if include_comments or selected_types:
            filtered = [
                e for e in filtered
                if (include_comments and e.user_comment and e.user_comment.strip()) or (e.event_type in selected_types)
            ]
        
        txt = self.txt_search.text().strip().lower()
        if txt:
            filtered = [e for e in filtered if (e.user_comment and txt in e.user_comment.lower())]
            
        self.events = filtered
        
        fixed_max = None
        episode_duration = 0
        if self.current_episode_id:
            for ep in self.episodes:
                if ep.id == self.current_episode_id:
                    episode_duration = ep.duration_seconds
                    break
        
        mode = "TIMESTAMP"
        segments = []
        if self.project.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value]:
            mode = "CUMULATIVE"
            segments, max_off = self._process_game_sessions(self.all_events)
            fixed_max = max_off
        elif self.project.media_type == MediaType.VIDEO.value:
            mode = "PROGRESS"
            if episode_duration > 0: fixed_max = episode_duration
            elif self.project.total_duration > 0: fixed_max = self.project.total_duration
            elif self.all_events:
                fixed_max = max((e.progress_current or 0) for e in self.all_events)
        else:
            if self.all_events:
                fixed_max = (self.all_events[-1].timestamp - self.all_events[0].timestamp).total_seconds() * 1.05
                
        self.timeline.set_events(self.events, total_duration=self.project.total_duration, layout_mode=mode, segments=segments, reset_view=reset_view, fixed_max=fixed_max)
        
        if not self.events:
            self.txt_details.setText("没有匹配的事件")
            self.image_container.clear()
            self.image_container.setText("No Events")
            return
            
        if selection_mode == "first":
            self.on_timeline_selected(0)
        elif selection_mode == "last":
            self.on_timeline_selected(len(self.events) - 1)

    def on_search_text_changed(self):
        self.search_timer.start(500)

    def add_new_event(self, event_log):
        if isinstance(event_log, dict):
            try: event_log = EventLog(**event_log)
            except: return
        self.all_events.append(event_log)
        self.update_statistics()
        self.apply_filter(reset_view=False, selection_mode="last")

    def handle_target_switched(self, title):
        if not title: return
        matched = None
        for ep in self.episodes:
            if ep.filename and ep.filename.lower() in title.lower(): matched = ep.id; break
        if not matched:
            for ep in self.episodes:
                if ep.title and ep.title.lower() in title.lower(): matched = ep.id; break
        if matched and matched != self.current_episode_id:
            for i in range(self.list_episodes.count()):
                item = self.list_episodes.item(i)
                if item.data(Qt.UserRole) == matched:
                    self.list_episodes.setCurrentRow(i)
                    self.on_episode_selected(item)
                    break

    def update_live_progress(self, event):
        if event.progress_current is not None:
            self.timeline.set_playback_pos(event.progress_current)
        if event.progress_total and event.progress_total > 0 and self.current_episode_id:
            for ep in self.episodes:
                if ep.id == self.current_episode_id:
                    if ep.duration_seconds < event.progress_total:
                        ep.duration_seconds = event.progress_total
                        with self.db_context([Episode]):
                            Episode.update(duration_seconds=event.progress_total).where(Episode.id == ep.id).execute()
                        self.apply_filter(reset_view=False)
                    break

    def update_statistics(self):
        counts = {"comments": 0, EventType.HIGHLIGHT.value: 0, EventType.LOWLIGHT.value: 0, EventType.BORED.value: 0}
        for e in self.all_events:
            if e.user_comment and e.user_comment.strip(): counts["comments"] += 1
            if e.event_type in counts: counts[e.event_type] += 1
        
        labels_map = {"comments": "📝 笔记", EventType.HIGHLIGHT.value: "✨ 高光", EventType.LOWLIGHT.value: "📉 低谷", EventType.BORED.value: "💤 无聊"}
        for k, lbl in self.stat_labels.items():
            lbl.setText(f"{labels_map.get(k, k)}: {counts.get(k, 0)}")
        self._update_filter_label_styles()

    def on_timeline_selected(self, index):
        if self.save_timer.isActive():
            self.save_timer.stop()
            self.save_comment_auto()
        self.show_event(index)
        self.timeline.set_current_index(index)

    def on_timeline_double_clicked(self, index):
        self.on_timeline_selected(index)
        if self.btn_jump.isEnabled():
            self.jump_to_video()

    def show_event(self, index):
        if not self.events or index < 0 or index >= len(self.events): return
        self.is_loading_data = True
        event = self.events[index]
        self.current_event_index = index
        self.lbl_timestamp.setText(event.timestamp.strftime("%Y-%m-%d %H:%M:%S"))
        
        details = f"类型: {event.event_type}\n"
        if event.sub_context:
            label = "章节"
            if "CPM:" in event.sub_context: label = "状态"
            details += f"{label}: {event.sub_context}\n"
        
        if event.progress_current:
            if self.project.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value, MediaType.NOVEL_MOBILE.value]:
                # Format seconds to HH:MM:SS
                s = int(event.progress_current)
                m, sec = divmod(s, 60)
                h, m = divmod(m, 60)
                details += f"游玩时长: {h:02d}:{m:02d}:{sec:02d}\n"
            else:
                details += f"进度: {event.progress_current}\n"
                
        self.txt_details.setText(details)
        
        # No OCR text set
        
        self.txt_comment.setText(event.user_comment if event.user_comment else "")
        
        if self.project.media_type in [MediaType.VIDEO.value, MediaType.WEB_VIDEO.value]:
             self.btn_jump.setEnabled(True)
             if event.progress_current is not None:
                 self.btn_jump.setText(f"▶ 跳转至 {str(timedelta(seconds=int(event.progress_current)))}")
             else:
                 self.btn_jump.setText("▶ 打开媒体文件")
        elif self.project.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value]:
             self.btn_jump.setEnabled(True)
             self.btn_jump.setText("🚀 启动游戏")
        else:
             self.btn_jump.setEnabled(False)
             self.btn_jump.setText("▶ 无法跳转")

        if event.screenshot_path and os.path.exists(event.screenshot_path):
            pixmap = QPixmap(event.screenshot_path)
            if not self.image_container.size().isEmpty():
                scaled = pixmap.scaled(self.image_container.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.image_container.setPixmap(scaled)
        else:
            self.image_container.setText("无快照可用")
            self.image_container.setPixmap(QPixmap())
        self.is_loading_data = False

    def jump_to_video(self):
        if self.project.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value]:
            if self.project.target_path and os.path.exists(self.project.target_path):
                os.startfile(self.project.target_path)
            else:
                QMessageBox.warning(self, "错误", "找不到文件")
            return

        target_seconds = 0
        if self.current_event_index >= 0 and self.events:
            if self.events[self.current_event_index].progress_current:
                target_seconds = self.events[self.current_event_index].progress_current
                
        if self.project.media_type == MediaType.WEB_VIDEO.value:
            # Simple web logic
            import webbrowser
            url = self.project.target_path
            if target_seconds > 0: url += f"&t={int(target_seconds)}" if "?" in url else f"?t={int(target_seconds)}"
            webbrowser.open(url)
            return

        # Use PlayerController
        video_path = self.project.target_path
        if self.current_episode_id:
             try:
                 ep = Episode.get_by_id(self.current_episode_id)
                 if ep.file_path and os.path.exists(ep.file_path): video_path = ep.file_path
             except: pass
             
        if not video_path or not os.path.exists(video_path):
            QMessageBox.warning(self, "错误", "视频文件不存在")
            return

        if not PlayerController.seek_potplayer(target_seconds, video_path):
            QMessageBox.critical(self, "错误", "无法启动播放器")

    def on_comment_changed(self):
        if not self.is_loading_data: self.save_timer.start(1000)

    def save_comment_auto(self):
        if self.current_event_index < 0 or not self.events: return
        event = self.events[self.current_event_index]
        new_comment = self.txt_comment.toPlainText()
        if event.user_comment == new_comment: return
        with self.db_context([EventLog]):
            EventLog.update(user_comment=new_comment).where(EventLog.id == event.id).execute()
        event.user_comment = new_comment
        self.timeline.update()
        self.update_statistics()

    def on_event_type_changed(self, index):
        if self.is_loading_data or self.current_event_index < 0: return
        event = self.events[self.current_event_index]
        new_type = self.combo_edit_type.itemData(index)
        if event.event_type == new_type: return
        
        old_type = event.event_type
        with self.db_context([EventLog]):
            EventLog.update(event_type=new_type).where(EventLog.id == event.id).execute()
        
        h, l, b = 0, 0, 0
        if old_type == EventType.HIGHLIGHT: h=-1
        elif old_type == EventType.LOWLIGHT: l=-1
        elif old_type == EventType.BORED: b=-1
        if new_type == EventType.HIGHLIGHT: h+=1
        elif new_type == EventType.LOWLIGHT: l+=1
        elif new_type == EventType.BORED: b+=1
        update_project_stats(self.db_id, highlight=h, lowlight=l, bored=b, database=self.private_db)
        
        event.event_type = new_type
        self.update_statistics()
        self.apply_filter(reset_view=False, selection_mode="none")
        # Restore selection
        for i, e in enumerate(self.events):
            if e.id == event.id:
                self.on_timeline_selected(i)
                break

    def delete_current_event(self):
        if self.current_event_index < 0: return
        event = self.events[self.current_event_index]
        if QMessageBox.question(self, "删除", "确认删除？", QMessageBox.Yes|QMessageBox.No) == QMessageBox.Yes:
            h, l, b = 0, 0, 0
            if event.event_type == EventType.HIGHLIGHT: h=-1
            elif event.event_type == EventType.LOWLIGHT: l=-1
            elif event.event_type == EventType.BORED: b=-1
            
            with self.db_context([EventLog]):
                EventLog.delete_by_id(event.id)
            if event.screenshot_path and os.path.exists(event.screenshot_path):
                try: os.remove(event.screenshot_path)
                except: pass
            
            if any([h, l, b]): update_project_stats(self.db_id, highlight=h, lowlight=l, bored=b, database=self.private_db)
            if event in self.all_events: self.all_events.remove(event)
            self.update_statistics()
            self.apply_filter(reset_view=False)

    def on_sync_toggled(self, checked):
        if checked:
            self.last_synced_time = -1.0
            self.sync_timer.start(1000)
        else:
            self.sync_timer.stop()

    def sync_with_potplayer(self):
        if self.txt_comment.hasFocus(): return
        
        hwnd = PlayerController.get_potplayer_hwnd()
        if not hwnd: return
        
        title = win32gui.GetWindowText(hwnd)
        if self.project.target_path:
            if os.path.basename(self.project.target_path).lower() not in title.lower(): return

        status, curr_ms, _ = PlayerController.get_playback_status(hwnd)
        if curr_ms <= 0: return
        
        target_sec = curr_ms / 1000.0
        if abs(target_sec - self.last_synced_time) < 0.5: return
        self.last_synced_time = target_sec
        
        closest = -1
        min_diff = float('inf')
        for i, evt in enumerate(self.events):
            if evt.progress_current is None: continue
            diff = abs(evt.progress_current - target_sec)
            if diff < min_diff:
                min_diff = diff
                closest = i
        if closest != -1 and closest != self.current_event_index:
            self.on_timeline_selected(closest)
