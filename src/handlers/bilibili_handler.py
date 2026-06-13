import threading
import uvicorn
import logging
import uuid
import webbrowser
from datetime import datetime
from PySide6.QtCore import QThread, Signal, QObject
import mss
import os

from src.interfaces.media_handler import BaseMediaHandler
from src.core.data_models import ReviewEvent, HandlerConfig, MediaType, EventType
from src.server.http_server import app, set_report_callback, BilibiliState

logger = logging.getLogger("BilibiliHandler")

class UvicornThread(QThread):
    def __init__(self, host="127.0.0.1", port=19527):
        super().__init__()
        self.host = host
        self.port = port
        self.server = None
        
    def run(self):
        config = uvicorn.Config(app, host=self.host, port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.server.run()
        
    def stop(self):
        if self.server:
            self.server.should_exit = True
            self.wait()

class BilibiliHandler(BaseMediaHandler):
    """
    Handler for Web Video (Bilibili) via Browser Extension
    """
    
    def __init__(self):
        super().__init__()
        self.server_thread = None
        self.last_state: BilibiliState = None
        self.is_monitoring = False
        
    def start_monitoring(self, config: HandlerConfig):
        self.config = config
        self.is_monitoring = True
        
        # Set callback
        set_report_callback(self.handle_report)
        
        # Start Server
        # Hardcoded port 19527 for now (could be configurable)
        if not self.server_thread:
            self.server_thread = UvicornThread(port=19527)
            self.server_thread.start()
            
        self.log_message.emit("Bilibili Handler Started. Listening on port 19527...")
        self.log_message.emit("Please ensure the Review Machine Extension is installed and active.")

        # Auto-open URL if provided
        if self.config.target_path and self.config.target_path.startswith("http"):
            try:
                self.log_message.emit(f"Opening URL: {self.config.target_path}")
                webbrowser.open(self.config.target_path)
            except Exception as e:
                self.error_occurred.emit(f"Failed to open URL: {e}")

    def stop_monitoring(self):
        self.is_monitoring = False
        set_report_callback(None)
        
        if self.heartbeat_timer:
            self.heartbeat_timer.stop()
            self.heartbeat_timer = None
            
        if self.server_thread:
            self.server_thread.stop()
            self.server_thread = None
        self.log_message.emit("Bilibili Handler Stopped.")

    def _on_heartbeat(self):
        """Called by QTimer to trigger automatic snapshot"""
        if not self.is_monitoring:
            return
            
        # Only snapshot if we have valid state (video is playing/loaded)
        if self.last_state:
            # Optional: Check if playing? 
            # BilibiliState doesn't strictly have 'is_playing', but we can infer or just snap.
            # For now, we snap if we have state.
            self.trigger_snapshot(EventType.HEARTBEAT)

    def handle_report(self, state: BilibiliState):
        """Callback from FastAPI server"""
        if not self.is_monitoring:
            return

        # Filtering Logic
        if self.config.target_path and self.config.target_path.strip():
            # If target_path (URL) is provided, only accept matching URLs
            target = self.config.target_path.strip()
            # Simple heuristic: Startswith, or if target is in current URL
            # Bilibili URLs often have params, so startswith is safer for base URL
            if not state.url.startswith(target) and target not in state.url:
                # Log only if we haven't logged this mismatch recently (to avoid spam)
                # But state changes frequently. Let's just return silently for now, 
                # or log debug.
                return
            
        self.last_state = state
        
        # Determine Event Type
        event_type = EventType.PROGRESS_UPDATE
        
        # If paused/ended, maybe we want to log it? 
        # For now, we mainly use this for progress updates to the UI timer
        
        # Create Event
        event = ReviewEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now(),
            media_type=MediaType.WEB_VIDEO,
            event_type=event_type,
            source_title=state.title,
            sub_context=state.uploader,
            url=state.url,
            process_name="Browser",
            progress_current=state.currentTime,
            progress_total=state.duration
        )
        
        self.event_received.emit(event)

    def trigger_snapshot(self, event_type="snapshot"):
        """
        Manually trigger a snapshot (F1/F2/F3)
        We use MSS to capture the screen because we can't easily ask the browser for a screenshot via HTTP 
        (unless we add that to the extension, but let's keep it simple for now).
        """
        if not self.last_state:
            self.log_message.emit("No video detected yet. Cannot snapshot.")
            return

        try:
            # 1. Capture Screen
            now = datetime.now()
            
            # Standardized Path: 
            # If storage_dir is set (project specific): {storage_dir}/{date}/
            # Else (legacy/global): snapshots/{project_name}/{date}/
            date_folder = now.strftime("%Y-%m-%d")
            
            if hasattr(self.config, 'storage_dir') and self.config.storage_dir:
                save_dir = os.path.join(self.config.storage_dir, date_folder)
            else:
                save_dir = os.path.join("snapshots", self.config.project_name, date_folder)
                
            os.makedirs(save_dir, exist_ok=True)
            
            # Filename
            ext = getattr(self.config, 'screenshot_format', 'png')
            quality = getattr(self.config, 'screenshot_quality', 100)
            
            time_str = now.strftime("%H-%M-%S")
            millis = now.strftime("%f")[:3]
            filename = f"{time_str}_{millis}.{ext}"
            filepath = os.path.join(save_dir, filename)
            
            with mss.mss() as sct:
                # Capture primary monitor for now
                # Ideally we'd find the browser window, but that requires pygetwindow + matching title
                # For MVP, full screen is safer.
                monitor = sct.monitors[1] 
                sct_img = sct.grab(monitor)
                
                if ext == 'jpg':
                    try:
                        from PIL import Image
                        img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
                        img.save(filepath, quality=quality)
                    except Exception:
                         mss.tools.to_png(sct_img.rgb, sct_img.size, output=filepath)
                else:
                    mss.tools.to_png(sct_img.rgb, sct_img.size, output=filepath)

            # 2. Create Event
            event = ReviewEvent(
                event_id=str(uuid.uuid4()),
                timestamp=datetime.now(),
                media_type=MediaType.WEB_VIDEO,
                event_type=event_type,
                screenshot_path=filepath,
                source_title=self.last_state.title,
                sub_context=self.last_state.uploader,
                url=self.last_state.url, # Important for jumping back!
                process_name="Browser",
                progress_current=self.last_state.currentTime,
                progress_total=self.last_state.duration,
                user_comment=""
            )
            
            self.event_received.emit(event)
            self.log_message.emit(f"Snapshot saved: {event_type} at {self.last_state.currentTime:.1f}s")
            
        except Exception as e:
            self.error_occurred.emit(f"Snapshot failed: {e}")

    def get_status(self) -> dict:
        if self.last_state:
            return {
                "status": "connected", 
                "title": self.last_state.title,
                "time": f"{self.last_state.currentTime:.0f}/{self.last_state.duration:.0f}"
            }
        return {"status": "waiting_for_browser"}

    def jump_to_timestamp(self, url: str, seconds: float):
        """
        Helper to open browser at specific time
        """
        if not url:
            return
        
        # Bilibili specific parameter: ?t=123
        target_url = f"{url}&t={int(seconds)}" if "?" in url else f"{url}?t={int(seconds)}"
        webbrowser.open(target_url)
