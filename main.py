import sys
import os
import logging
import ctypes
from PySide6.QtWidgets import QApplication, QMainWindow, QTabWidget, QMessageBox, QTabBar
from PySide6.QtCore import Slot, QThread, Signal
from PySide6.QtGui import QAction
from src.core.data_models import EventType

# --- Windows Hotkey Constants ---
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79
VK_F13 = 0x7C
VK_F14 = 0x7D
VK_F15 = 0x7E

WM_HOTKEY = 0x0312

# Ensure src is in path
sys.path.append(os.path.join(os.path.dirname(__file__), 'src'))

# pylint: disable=wrong-import-position
from src.core.database import init_db, Project, ensure_db_schema
from src.core.data_models import MediaType, HandlerConfig
from src.core.db_worker import DbWorker
from src.core.project_manager import ProjectPackageManager
from src.ui.project_manager import ProjectManagerWidget
from src.ui.monitoring_dashboard import MonitoringDashboard
from src.ui.global_settings import GlobalSettingsWidget
from src.ui.review_dashboard import ReviewDashboard

# Import Handlers
from src.handlers.factory import HandlerFactory
from src.core.auto_observer import AutoObserver

from src.ui.styles.manager import ThemeManager

# Configure Logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("Main")

class MainWindow(QMainWindow):
    sig_save_event = Signal(int, object) # Signal to request async save

    def __init__(self):
        super().__init__()
        self.setWindowTitle("点评机")
        self.resize(1200, 800)
        
        # Auto Observer (Init first)
        self.observer = AutoObserver()
        self.observer.project_detected.connect(self.start_monitoring_session)
        
        # Central Tab Widget
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.setCentralWidget(self.tabs)
        
        # 1. Project Manager (Permanent)
        self.project_manager = ProjectManagerWidget()
        self.project_manager.project_selected.connect(self.start_monitoring_session)
        self.project_manager.preview_requested.connect(self.open_project_preview)
        self.project_manager.project_deleted.connect(self.on_project_deleted)
        self.project_manager.projects_updated.connect(self.observer.set_projects)
        
        # Sync initial projects
        self.observer.set_projects(self.project_manager.projects)
        
        self.tabs.addTab(self.project_manager, "🏠 项目列表")
        self.tabs.tabBar().setTabButton(0, QTabBar.RightSide, None) # Hide close button for tab 0
        self.tabs.tabBar().setTabButton(0, QTabBar.LeftSide, None)
        
        # 2. Monitoring Dashboard (Permanent)
        self.dashboard = MonitoringDashboard()
        self.dashboard.stop_requested.connect(self.stop_monitoring_session)
        self.dashboard.duration_updated.connect(self.on_duration_updated)
        self.tabs.addTab(self.dashboard, "📝 监控日志")
        self.tabs.tabBar().setTabButton(1, QTabBar.RightSide, None) # Hide close button for tab 1
        self.tabs.tabBar().setTabButton(1, QTabBar.LeftSide, None)
        
        # 3. Global Settings (Permanent)
        self.settings = GlobalSettingsWidget()
        self.tabs.addTab(self.settings, "⚙️ 全局设置")
        self.tabs.tabBar().setTabButton(2, QTabBar.RightSide, None) # Hide close button for tab 2
        self.tabs.tabBar().setTabButton(2, QTabBar.LeftSide, None)
        
        # Current Handler State
        self.current_handler = None
        self.current_project_id = None # This keeps the PATH (str) for UI logic
        self.current_project_db_id = None # This keeps the DB ID (int) for database logic
        self.session_waiting_for_target = False
        
        # Connect Settings
        self.settings.settings_changed.connect(self.on_settings_changed)
        
        # Initial State
        self.on_settings_changed()
        
        # Setup DB Worker Thread
        self.db_thread = QThread()
        self.db_worker = DbWorker()
        self.db_worker.moveToThread(self.db_thread)
        self.db_thread.start()
        
        # Connect DB Worker Signals
        self.db_worker.event_saved.connect(self.on_event_saved_to_db)
        self.db_worker.error_occurred.connect(lambda e: logger.error("Async DB Error: %s", e))
        
        # Connect Request Signal
        self.sig_save_event.connect(self.db_worker.save_event)
        
        # Register System Hotkeys (Native Windows API)
        self.register_global_hotkeys()
        
        # Initialize Menu Bar
        self.create_menu_bar()

    def create_menu_bar(self):
        """Create Application Menu Bar"""
        menu_bar = self.menuBar()
        
        # File Menu
        file_menu = menu_bar.addMenu("文件 (&F)")
        
        # New Project
        new_proj_act = QAction("新建项目 (&N)", self)
        new_proj_act.setShortcut("Ctrl+N")
        new_proj_act.triggered.connect(self.project_manager.create_project)
        file_menu.addAction(new_proj_act)
        
        # Open Project
        open_proj_act = QAction("打开项目 (&O)", self)
        open_proj_act.setShortcut("Ctrl+O")
        open_proj_act.triggered.connect(self.project_manager.open_existing_project)
        file_menu.addAction(open_proj_act)
        
        file_menu.addSeparator()
        
        # Exit
        exit_act = QAction("退出 (&X)", self)
        exit_act.setShortcut("Alt+F4")
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)
        
        # Help Menu
        help_menu = menu_bar.addMenu("帮助 (&H)")
        
        about_act = QAction("关于 (&A)", self)
        about_act.triggered.connect(lambda: QMessageBox.about(self, "关于", "点评机 v1.0\n基于工程文件架构"))
        help_menu.addAction(about_act)

    def register_global_hotkeys(self):
        """Register system-wide hotkeys using user32.dll"""
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            
            # Unregister first to be safe
            for i in range(101, 104): user32.UnregisterHotKey(hwnd, i)
            for i in range(201, 204): user32.UnregisterHotKey(hwnd, i)
            
            # 1. Industrial Standard F13-F15 (Single Key)
            if not user32.RegisterHotKey(hwnd, 101, 0, VK_F13):
                logger.warning("Failed to register F13")
            if not user32.RegisterHotKey(hwnd, 102, 0, VK_F14):
                logger.warning("Failed to register F14")
            if not user32.RegisterHotKey(hwnd, 103, 0, VK_F15):
                logger.warning("Failed to register F15")
                
            # 2. Complex Combo (Ctrl+Alt+Shift+F8/F9/F10)
            if not user32.RegisterHotKey(hwnd, 201, MOD_CONTROL | MOD_ALT | MOD_SHIFT, VK_F8):
                logger.warning("Failed to register Ctrl+Alt+Shift+F8")
            if not user32.RegisterHotKey(hwnd, 202, MOD_CONTROL | MOD_ALT | MOD_SHIFT, VK_F9):
                logger.warning("Failed to register Ctrl+Alt+Shift+F9")
            if not user32.RegisterHotKey(hwnd, 203, MOD_CONTROL | MOD_ALT | MOD_SHIFT, VK_F10):
                logger.warning("Failed to register Ctrl+Alt+Shift+F10")
                
            logger.info("System-wide hotkeys registered via Windows API.")
            
        except Exception as e:
            logger.error(f"Failed to register hotkeys: {e}")

    def nativeEvent(self, eventType, message):
        """Handle Windows Native Events (WM_HOTKEY)"""
        try:
            if eventType == b"windows_generic_MSG" or eventType == b"windows_dispatcher_MSG":
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    hotkey_id = msg.wParam
                    self.handle_hotkey(hotkey_id)
                    return True, 0
        except Exception as e:
            pass # Ignore errors in event loop
        return super().nativeEvent(eventType, message)

    def handle_hotkey(self, hotkey_id):
        """Dispatch hotkey event to current handler"""
        if not self.current_handler:
            return

        event_type = None
        if hotkey_id in [101, 201]:
            event_type = EventType.HIGHLIGHT
        elif hotkey_id in [102, 202]:
            event_type = EventType.LOWLIGHT
        elif hotkey_id in [103, 203]:
            event_type = EventType.BORED
            
        if event_type:
            logger.info(f"Global Hotkey Triggered: ID={hotkey_id} -> {event_type}")
            # Run in a safe way
            self.current_handler.trigger_snapshot(event_type)

    def on_settings_changed(self):
        """Handle global settings changes, specifically auto-observer"""
        is_auto = self.settings.chk_auto_detect.isChecked()
        
        # Update Dashboard UI if monitoring
        if self.current_handler:
            self.dashboard.set_auto_mode(is_auto)

        if self.session_waiting_for_target:
            self.observer.set_interval_ms(1000)
            self.observer.start()
            logger.info("等待目标中：已启用抢占式自动切换")
            return

        self.observer.set_interval_ms(5000)

        if is_auto:
            if not self.current_handler:
                self.observer.start()
                logger.info("自动监控已启动")
        else:
            self.observer.stop()
            logger.info("自动监控已停止")

    def _cleanup_current_session(self, append_log: bool = True, restart_observer: bool = True):
        self.dashboard.stop_session()

        if self.current_handler:
            self.current_handler.stop_monitoring()
            self.current_handler = None

        self.current_project_id = None
        self.current_project_db_id = None
        self.session_waiting_for_target = False

        if append_log:
            self.dashboard.append_log("⏹ 监控会话已停止。")

        self.project_manager.reload_library()

        if restart_observer:
            self.on_settings_changed()

    def close_tab(self, index):
        # Don't allow closing permanent tabs (0, 1, 2)
        if index <= 2:
            return
        widget = self.tabs.widget(index)
        self.tabs.removeTab(index)
        widget.deleteLater()

    @Slot(str)
    def open_project_preview(self, project_path: str):
        # Check if already open
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if isinstance(widget, ReviewDashboard) and widget.project_id == project_path:
                self.tabs.setCurrentIndex(i)
                return
        
        # Open new tab
        try:
            # Always use private DB for preview windows to avoid polluting global state (db_proxy)
            from peewee import SqliteDatabase
            db_path = os.path.join(project_path, "project.db")
            private_db = SqliteDatabase(db_path, pragmas={'journal_mode': 'wal'})
            
            # Ensure schema/migrations on this private connection
            ensure_db_schema(private_db)
            
            # Fetch project info using this private connection
            with private_db.bind_ctx([Project]):
                project = Project.select().first()

            preview_widget = ReviewDashboard(project_path, private_db=private_db)
            index = self.tabs.addTab(preview_widget, f"📁 {project.name}")
            self.tabs.setCurrentIndex(index)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法打开预览: {e}")

    @Slot(str)
    def on_project_deleted(self, project_path: str):
        if self.current_project_id == project_path:
            self.stop_monitoring_session()

        for i in range(self.tabs.count() - 1, -1, -1):
            widget = self.tabs.widget(i)
            if isinstance(widget, ReviewDashboard) and widget.project_id == project_path:
                self.close_tab(i)

    @Slot(str)
    def start_monitoring_session(self, project_path: str):
        # If already monitoring another project, ask to stop?
        if self.current_handler:
            if self.session_waiting_for_target:
                self._cleanup_current_session(append_log=False, restart_observer=False)
            else:
                QMessageBox.warning(self, "忙碌中", "请先停止当前的监控会话。")
                return

        try:
            # Stop observer while session is active
            self.observer.stop()
            
            # Switch DB and Load Project
            ProjectPackageManager.open_project(project_path)
            project = Project.select().first()
            
            logger.info("Starting project: %s (%s)", project.name, project.media_type)
            
            # 1. Instantiate Handler
            self.current_handler = HandlerFactory.get_handler(project.media_type)
            
            if not self.current_handler:
                QMessageBox.critical(self, "错误", f"不支持的媒体类型: {project.media_type}")
                return
                
            # 2. Configure Handler
            episodes = list(project.episodes)
            episode_filenames = [ep.filename for ep in episodes if ep.filename]
            
            config = HandlerConfig(
                project_name=project.name,
                target_path=project.target_path,
                target_name=project.target_name,
                interval_seconds=project.config_interval,
                enable_ocr=project.config_enable_ocr,
                enable_snapshot=project.config_enable_snapshot,
                episode_filenames=episode_filenames,
                storage_dir=os.path.join(project_path, "snapshots"),
                screenshot_format=getattr(project, 'config_screenshot_format', 'png'),
                screenshot_quality=getattr(project, 'config_screenshot_quality', 100)
            )
            
            # 3. Connect Signals
            # Save to DB
            self.current_project_id = project_path
            self.current_project_db_id = project.id
            self.current_handler.event_received.connect(self.save_event_to_db)
            self.current_handler.event_received.connect(self.on_handler_event)
            
            # Cross-Project Conflict Detection
            if hasattr(self.current_handler, 'target_switched'):
                self.current_handler.target_switched.connect(self.on_handler_target_switched)
            
            # Update Dashboard
            self.current_handler.event_received.connect(self.dashboard.handle_event)
            self.current_handler.error_occurred.connect(lambda e: self.dashboard.append_log(f"ERROR: {e}"))
            self.current_handler.log_message.connect(self.dashboard.append_log)
            
            # 4. Start
            self.current_handler.start_monitoring(config)
            
            # 5. Switch View to Dashboard
            stats = {
                "total_duration": project.total_duration,
                "total_highlights": project.total_highlights,
                "total_lowlights": project.total_lowlights,
                "total_bored": project.total_bored
            }
            self.dashboard.start_session(project.name, project.target_name, project.media_type, stats)
            self.dashboard.set_auto_mode(self.settings.chk_auto_detect.isChecked())
            
            if project.media_type in [MediaType.GAME.value, MediaType.NOVEL_PC.value, MediaType.NOVEL_MOBILE.value]:
                self.session_waiting_for_target = True
                self.on_settings_changed()
            
        except Exception as e:
            logger.exception("Failed to start session")
            QMessageBox.critical(self, "Error", f"Failed to start session: {str(e)}")

    def stop_monitoring_session(self):
        self._cleanup_current_session()

    @Slot(object)
    def save_event_to_db(self, event):
        """Called by Handler when a new event occurs"""
        if self.current_project_id:
            try:
                if event and getattr(event, "event_type", None) in ["target_lost", "target_found", EventType.TARGET_LOST, EventType.TARGET_FOUND]:
                    return
            except Exception:
                pass
            # Pass DB ID (int)
            self.sig_save_event.emit(self.current_project_db_id, event)

    @Slot(object)
    def on_handler_event(self, event):
        try:
            event_type = getattr(event, "event_type", None)
            if event_type in ["target_lost", EventType.TARGET_LOST]:
                self.session_waiting_for_target = True
                self.on_settings_changed()
                return

            if event_type in ["target_found", EventType.TARGET_FOUND]:
                self.session_waiting_for_target = False
                self.observer.stop()
                return
        except Exception:
            return

    def on_event_saved_to_db(self, saved_log):
        """Called when DB worker successfully saves an event"""
        if not self.current_project_id:
            return
            
        # Update UI if ReviewDashboard is open for this project
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            # Match by Path
            if isinstance(widget, ReviewDashboard) and widget.project_id == self.current_project_id:
                widget.add_new_event(saved_log)

    def on_duration_updated(self, delta: float):
        """Update project duration in DB via Worker"""
        if self.current_project_id:
            self.db_worker.update_duration(self.current_project_db_id, delta)

    @Slot(str)
    def on_handler_target_switched(self, new_title: str):
        """
        Called when VideoHandler performs a Smart Switch to a new window.
        Forward to active ReviewDashboard for episode linking.
        """
        if not self.current_project_id: return
        
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if isinstance(widget, ReviewDashboard) and widget.project_id == self.current_project_id:
                widget.handle_target_switched(new_title)
                break

    def closeEvent(self, event):
        """Ensure threads are stopped on close"""
        # Unregister Hotkeys
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            for i in range(101, 104): user32.UnregisterHotKey(hwnd, i)
            for i in range(201, 204): user32.UnregisterHotKey(hwnd, i)
        except Exception:
            pass
            
        self.stop_monitoring_session()
        if self.db_thread.isRunning():
            self.db_thread.quit()
            self.db_thread.wait()
        super().closeEvent(event)

def main():
    app = QApplication(sys.argv)
    
    # Apply modern theme
    ThemeManager.apply_theme(app)
    
    # Ensure DB is ready
    try:
        init_db()
    except Exception as e:
        QMessageBox.critical(None, "数据库错误", f"数据库初始化失败: {e}")
        return

    window = MainWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
