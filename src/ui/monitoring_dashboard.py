from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QTextEdit, 
                               QPushButton, QHBoxLayout)
from PySide6.QtCore import Signal, QDateTime, QTimer
from src.core.data_models import ReviewEvent

class MonitoringDashboard(QWidget):
    stop_requested = Signal() # Emitted when user clicks Stop
    duration_updated = Signal(float) # Emits duration delta (seconds) to save to DB
    
    def __init__(self):
        super().__init__()
        self.total_stats = {
            "total_duration": 0.0,
            "total_highlights": 0,
            "total_lowlights": 0,
            "total_bored": 0
        }
        self.session_stats = {
            "time_elapsed": 0,
            "highlight_count": 0,
            "lowlight_count": 0,
            "bored_count": 0
        }
        
        self.is_monitoring = False
        self.is_paused = False
        self.current_media_type = None
        self.current_project_name = None
        self.current_target_name = None
        self.autosave_counter = 0
        self.unsaved_duration = 0.0
        
        self.setup_ui()
        
        # Internal Timer for tracking wall-clock duration
        self.timer = QTimer()
        self.timer.timeout.connect(self.on_timer_tick)
        self.timer.setInterval(1000) # 1 second
        
    def setup_ui(self):
        layout = QVBoxLayout(self)
        
        # Status Header
        self.status_label = QLabel("正在初始化...")
        self.status_label.setObjectName("SubHeader")
        self.status_label.setStyleSheet("color: #22C55E;") # Success color
        layout.addWidget(self.status_label)
        
        # Real-time Stats Panel
        stats_layout = QHBoxLayout()
        
        # Timer
        self.time_label = QLabel("⏱️ 00:00:00")
        self.time_label.setObjectName("StatTimer")
        stats_layout.addWidget(self.time_label)
        
        stats_layout.addStretch()
        
        # Counters
        self.lbl_highlight = QLabel("👍 0 (高光)")
        self.lbl_highlight.setObjectName("StatHighlight")
        self.lbl_lowlight = QLabel("👎 0 (低谷)") 
        self.lbl_lowlight.setObjectName("StatLowlight")
        self.lbl_bored = QLabel("😴 0 (无聊)")
        self.lbl_bored.setObjectName("StatBored")
        
        stats_layout.addWidget(self.lbl_highlight)
        stats_layout.addSpacing(20)
        stats_layout.addWidget(self.lbl_lowlight)
        stats_layout.addSpacing(20)
        stats_layout.addWidget(self.lbl_bored)
        
        layout.addLayout(stats_layout)
        
        # Event Log
        layout.addWidget(QLabel("监控日志:"))
        self.log_area = QTextEdit()
        self.log_area.setReadOnly(True)
        self.log_area.setObjectName("LogArea")
        layout.addWidget(self.log_area)
        
        # Controls
        btn_layout = QHBoxLayout()
        self.btn_stop = QPushButton("停止监控 (⏹)")
        self.btn_stop.setProperty("class", "danger")
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_stop)
        layout.addLayout(btn_layout)
        
    def start_session(self, project_name: str, target: str, media_type: str, initial_stats: dict = None):
        self.current_project_name = project_name
        self.current_target_name = target
        self.is_paused = media_type in ["game", "novel_pc", "novel_mobile"]

        if self.is_paused:
            self.status_label.setText(f"正在搜索: {project_name} (等待目标窗口...)")
            self.status_label.setStyleSheet("color: #EAB308;")
        else:
            self.status_label.setText(f"正在监控: {project_name} ({target})")
            self.status_label.setStyleSheet("color: #22C55E;")
        self.log_area.clear()
        self.append_log(f"已启动会话: {project_name}...")
        
        self.current_media_type = media_type
        
        # Reset Session Stats
        self.session_stats = {"time_elapsed": 0, "highlight_count": 0, "lowlight_count": 0, "bored_count": 0}
        
        # Load Total Stats
        if initial_stats:
            self.total_stats = initial_stats.copy()
            
        self.update_stats_ui()
        
        self.is_monitoring = True
        self.timer.start()

    def set_auto_mode(self, enabled: bool):
        """Update UI based on auto-detection state"""
        if enabled:
            self.btn_stop.setText("停止监控 (⏹) / 自动切换开")
            self.btn_stop.setEnabled(True)
            self.btn_stop.setProperty("class", "danger")
        else:
            self.btn_stop.setText("Stop Monitoring (⏹)")
            self.btn_stop.setEnabled(True)
            self.btn_stop.setProperty("class", "danger")
            
        # Re-polish to update style
        self.btn_stop.style().unpolish(self.btn_stop)
        self.btn_stop.style().polish(self.btn_stop)

        
    def on_timer_tick(self):
        if not self.is_monitoring: return

        if self.is_paused:
            self.update_time_label()
            return
        
        # Auto-increment duration for types that don't send progress updates (e.g., Game, Novel)
        # Video sends "progress_update" events, so we skip auto-incrementing to avoid double counting or counting when paused.
        # We use a simple heuristic: if it's NOT video, we count time.
        # Ideally, the Handler should control "Active/Paused" state explicitly, but this works for MVP.
        if self.current_media_type not in ["video", "web_video"]:
            self.session_stats["time_elapsed"] += 1
            self.total_stats["total_duration"] += 1
            self.unsaved_duration += 1.0
        
        self.update_time_label()
        
        # Emit update every 30 seconds to save progress
        self.autosave_counter += 1
        if self.autosave_counter >= 30:
            if self.unsaved_duration > 0:
                self.duration_updated.emit(self.unsaved_duration)
                self.unsaved_duration = 0.0
            self.autosave_counter = 0

    def update_time_label(self):
        # Format Session Time
        s = self.session_stats["time_elapsed"]
        sh, sm, ss = s // 3600, (s % 3600) // 60, s % 60
        
        # Format Total Time
        ts = int(self.total_stats["total_duration"])
        th, tm = ts // 3600, (ts % 3600) // 60
        
        self.time_label.setText(f"⏱️ {sh:02d}:{sm:02d}:{ss:02d} (总计: {th}h {tm}m)")

    def stop_session(self):
        self.is_monitoring = False
        self.timer.stop()
        # Emit remaining time
        if self.unsaved_duration > 0:
            self.duration_updated.emit(self.unsaved_duration)
            self.unsaved_duration = 0.0

    def update_stats_ui(self):
        self.update_time_label()
        
        # Refresh Counters UI
        h = self.session_stats['highlight_count']
        th = self.total_stats['total_highlights']
        self.lbl_highlight.setText(f"👍 {h} (总计: {th})")
        
        l = self.session_stats['lowlight_count']
        tl = self.total_stats['total_lowlights']
        self.lbl_lowlight.setText(f"👎 {l} (总计: {tl})")
        
        b = self.session_stats['bored_count']
        tb = self.total_stats['total_bored']
        self.lbl_bored.setText(f"😴 {b} (总计: {tb})")

    def append_log(self, message: str):
        timestamp = QDateTime.currentDateTime().toString("HH:mm:ss")
        self.log_area.append(f"[{timestamp}] {message}")
        
    def handle_event(self, event: ReviewEvent):
        """Slot to handle incoming events from the handler"""
        
        # --- 0. Handle Target Lost ---
        if event.event_type == "target_lost":
            self.is_paused = True
            reason = getattr(event, "sub_context", None) or ""
            if self.current_media_type in ["video", "web_video"]:
                self.status_label.setText(f"已暂停: {self.current_project_name} (等待继续...)")
                self.status_label.setStyleSheet("color: #EAB308;")
                if reason:
                    self.append_log(f"⏸ 视频已暂停/不可用：{reason}")
                else:
                    self.append_log("⏸ 视频已暂停/不可用")
            else:
                self.status_label.setText(f"正在搜索: {self.current_project_name} (等待目标窗口...)")
                self.status_label.setStyleSheet("color: #EAB308;") # Warning Yellow
                self.append_log("⚠️ 目标窗口已关闭，正在等待重新连接...")
            return

        if event.event_type == "target_found":
            self.is_paused = False
            if self.current_project_name:
                shown_target = self.current_target_name or ""
                self.status_label.setText(f"正在监控: {self.current_project_name} ({shown_target})")
            self.status_label.setStyleSheet("color: #22C55E;")
            if self.current_media_type in ["video", "web_video"]:
                self.append_log("▶️ 视频已恢复")
            else:
                self.append_log("✅ 目标窗口已重新连接")
            return

        # --- 1. Dynamic Target Update ---
        if event.source_title and event.source_title != self.current_target_name:
            self.current_target_name = event.source_title
            # Update Header
            self.status_label.setText(f"正在监控: {self.current_project_name} ({self.current_target_name})")
            self.status_label.setStyleSheet("color: #22C55E;")
            if self.is_paused:
                self.is_paused = False
            # Log the switch
            self.append_log(f"🔄 目标切换: {self.current_target_name}")
            
            # Reset Session Stats
            self.session_stats = {
                "time_elapsed": 0,
                "highlight_count": 0,
                "lowlight_count": 0,
                "bored_count": 0
            }
            self.update_stats_ui()
            self.append_log("✨ 会话状态已重置")

        # Distinguish between CPM (Game) and Progress (Video)
        progress_info = ""
        
        # Update Timer (Video)
        if event.media_type in ["video", "web_video"] and event.event_type == "progress_update":
             self.session_stats["time_elapsed"] += 1
             self.total_stats["total_duration"] += 1
             self.unsaved_duration += 1.0
             self.update_time_label()
             return

        # Update Counters
        if event.event_type == "highlight":
            self.session_stats["highlight_count"] += 1
            self.total_stats["total_highlights"] += 1
        elif event.event_type == "lowlight":
            self.session_stats["lowlight_count"] += 1
            self.total_stats["total_lowlights"] += 1
        elif event.event_type == "bored":
            self.session_stats["bored_count"] += 1
            self.total_stats["total_bored"] += 1
            
        self.update_stats_ui() # Refresh counters

        # --- 2. Enhanced Logging ---
        
        # Label Mapping
        EVENT_LABELS = {
            "highlight": "✨ 已记录高光",
            "lowlight": "🥀 已记录低谷",
            "bored": "🥱 已记录无聊",
            "snapshot": "📸 自动快照",
            "heartbeat": "💓 心跳检测",
            "text_update": "📝 文本更新"
        }
        
        event_label = EVENT_LABELS.get(event.event_type, f"事件: {event.event_type}")

        # Construct Message
        msg = f"{event_label}"
        
        # Removed OCR Text logging logic
            
        # Add Technical Info (CPM / Progress) in parenthesis
        tech_info = []
        if event.media_type == "game" and event.progress_current is not None:
             s = int(event.progress_current)
             m, sec = divmod(s, 60)
             h, m = divmod(m, 60)
             time_str = f"{h:02d}:{m:02d}:{sec:02d}"
             tech_info.append(f"时长: {time_str}")
        elif event.progress_current is not None:
             tech_info.append(f"进度: {event.progress_current}")
             
        if tech_info:
            msg += f" ({', '.join(tech_info)})"

        self.append_log(msg)
