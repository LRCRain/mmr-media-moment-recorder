import time
import threading
import uuid
import os
from datetime import datetime
from typing import Optional
import mss
import mss.tools
import cv2
import numpy as np
import win32gui
from PySide6.QtCore import Signal

from src.interfaces.media_handler import BaseMediaHandler
from src.core.data_models import ReviewEvent, HandlerConfig, MediaType, EventType
from src.services.player_controller import PlayerController

class WindowDetector:
    """Helper class to find and track target windows."""
    def __init__(self, config: HandlerConfig):
        self.config = config
        self.target_hwnd = None
        self.is_potplayer = False
        
    def find_target_window(self) -> bool:
        """
        Search for the target window based on config.
        Returns True if found and set.
        """
        found_hwnd = None
        is_pot = False
        
        def callback(hwnd, _):
            nonlocal found_hwnd, is_pot
            if found_hwnd: return False

            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                match = self.config.target_name.lower() in title.lower()
                
                # Check episode filenames
                if not match and self.config.episode_filenames:
                    if any(fname.lower() in title.lower() for fname in self.config.episode_filenames):
                        match = True
                
                if match:
                    found_hwnd = hwnd
                    class_name = win32gui.GetClassName(hwnd)
                    is_pot = "PotPlayer" in class_name
                    return False
            return True
        
        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            pass
            
        if found_hwnd:
            self.target_hwnd = found_hwnd
            self.is_potplayer = is_pot
            return True
        return False

    def find_any_potplayer(self) -> Optional[tuple[int, str]]:
        """Fallback: Find ANY visible PotPlayer window."""
        found_hwnd = None
        title = ""
        
        def callback(hwnd, _):
            nonlocal found_hwnd, title
            if found_hwnd: return False
            
            if win32gui.IsWindowVisible(hwnd):
                if "PotPlayer" in win32gui.GetClassName(hwnd):
                    found_hwnd = hwnd
                    title = win32gui.GetWindowText(hwnd)
                    return False
            return True

        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            pass
            
        return (found_hwnd, title) if found_hwnd else None

    def check_smart_switch(self, current_hwnd) -> tuple[bool, str, int, str]:
        """
        Check if we should switch focus to another window.
        Returns: (should_switch, reason, new_hwnd, new_title)
        """
        try:
            fg_hwnd = win32gui.GetForegroundWindow()
            if not fg_hwnd or (current_hwnd and fg_hwnd == current_hwnd):
                return False, "", 0, ""

            fg_title = win32gui.GetWindowText(fg_hwnd)
            fg_class = win32gui.GetClassName(fg_hwnd)
            
            # 1. Explicit Match
            if self.config.target_name.lower() in fg_title.lower():
                return True, "Title Match", fg_hwnd, fg_title
            
            # 2. Episode Match
            if any(fname.lower() in fg_title.lower() for fname in self.config.episode_filenames):
                return True, "Episode Match", fg_hwnd, fg_title
            
            # 3. Smart PotPlayer Logic
            if "PotPlayer" in fg_class:
                status, _, _ = PlayerController.get_playback_status(fg_hwnd)
                # If Playing (2)
                if status == 2:
                    return True, "Smart Switching (Playing)", fg_hwnd, fg_title
                    
        except Exception:
            pass
            
        return False, "", 0, ""

class PlaybackState:
    """Helper class to track playback status (Pause/Resume/Progress)."""
    def __init__(self, detector: WindowDetector):
        self.detector = detector
        self.is_paused = False
        self.pause_start_time = None
        self.total_paused_duration = 0.0
        self.last_frame = None
        self.still_frame_count = 0
        
    def reset(self):
        self.is_paused = False
        self.pause_start_time = None
        self.total_paused_duration = 0.0
        self.last_frame = None
        self.still_frame_count = 0

    def check_pause_state(self) -> Optional[str]:
        """
        Check if pause state changed. 
        Returns 'paused', 'resumed', or None.
        """
        hwnd = self.detector.target_hwnd
        if not hwnd: return None
        
        # 1. API Strategy (PotPlayer)
        if self.detector.is_potplayer:
            status, _, _ = PlayerController.get_playback_status(hwnd)
            # 0=Stopped, 1=Paused, 2=Running
            # Treat Stopped(0) and Paused(1) as paused
            is_actually_paused = (status == 1 or status == 0)
            
            if is_actually_paused != self.is_paused:
                self.is_paused = is_actually_paused
                if self.is_paused:
                    self.pause_start_time = datetime.now()
                    return "paused"
                else:
                    self._update_total_pause()
                    return "resumed"
            return None

        # 2. Image Diff Strategy (Fallback)
        try:
            rect = win32gui.GetWindowRect(hwnd)
            x, y, x2, y2 = rect
            w, h = x2 - x, y2 - y
            
            if w <= 0 or h <= 0: return None
            
            with mss.mss() as sct:
                monitor = {"top": y, "left": x, "width": w, "height": h}
                img = np.array(sct.grab(monitor))
                gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
                small = cv2.resize(gray, (100, 100))
                
                if self.last_frame is not None:
                    score = cv2.mean(cv2.absdiff(small, self.last_frame))[0]
                    
                    if score < 2.0: # Still
                        self.still_frame_count += 1
                        if self.still_frame_count >= 5 and not self.is_paused:
                            self.is_paused = True
                            self.pause_start_time = datetime.now()
                            self.last_frame = small
                            return "paused"
                    else: # Motion
                        self.still_frame_count = 0
                        if self.is_paused:
                            self.is_paused = False
                            self._update_total_pause()
                            self.last_frame = small
                            return "resumed"
                
                self.last_frame = small
        except Exception:
            pass
            
        return None

    def _update_total_pause(self):
        if self.pause_start_time:
            delta = (datetime.now() - self.pause_start_time).total_seconds()
            self.total_paused_duration += delta
            self.pause_start_time = None

    def get_progress(self, start_time: datetime) -> tuple[float, float]:
        """Get (current, total) progress in seconds."""
        hwnd = self.detector.target_hwnd
        
        # 1. API
        if self.detector.is_potplayer and hwnd:
            _, curr_ms, total_ms = PlayerController.get_playback_status(hwnd)
            if total_ms > 0:
                return curr_ms / 1000.0, total_ms / 1000.0
        
        # 2. Timer Fallback
        if not start_time:
            return 0.0, 0.0
            
        elapsed = (datetime.now() - start_time).total_seconds()
        current_pause = 0.0
        if self.is_paused and self.pause_start_time:
            current_pause = (datetime.now() - self.pause_start_time).total_seconds()
            
        real = elapsed - self.total_paused_duration - current_pause
        return max(0.0, real), 0.0

class VideoHandler(BaseMediaHandler):
    """
    Video Handler (Refactored)
    - Separated Window Detection
    - Separated Playback State
    - Removed OCR
    """
    
    target_switched = Signal(str)

    def __init__(self):
        super().__init__()
        self.monitoring_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.start_time = None
        
        # Helpers
        self.detector = None
        self.state = None
        
        self._ui_target_present = False
        self._ui_paused_state = False

    def start_monitoring(self, config: HandlerConfig):
        if self.is_running: return

        self.config = config
        self.is_running = True
        self._stop_event.clear()
        self.start_time = datetime.now()
        
        # Initialize Helpers
        self.detector = WindowDetector(config)
        self.state = PlaybackState(self.detector)
        
        # Initial Search
        self.detector.find_target_window()
        
        self.monitoring_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitoring_thread.start()
        
        print(f"[VideoHandler] Started monitoring: {config.target_name}")

    def stop_monitoring(self):
        if not self.is_running: return
        self.is_running = False
        self._stop_event.set()
        if self.monitoring_thread:
            self.monitoring_thread.join(timeout=2.0)
        print("[VideoHandler] Stopped.")

    def get_status(self) -> dict:
        """Return current status."""
        return {
            "running": self.is_running,
            "target": self.config.target_name if self.config else None,
            "paused": self.state.is_paused if self.state else False
        }

    def trigger_snapshot(self, event_type=EventType.SNAPSHOT):
        if not self.is_running or not self.detector.target_hwnd:
            return

        # 1. Capture
        screenshot_path = self._capture_window()
        
        # 2. Progress
        curr, total = self.state.get_progress(self.start_time)
        
        # 3. Title
        actual_title = win32gui.GetWindowText(self.detector.target_hwnd)
        
        # 4. Create Event (No OCR)
        event = ReviewEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now(),
            media_type=MediaType.VIDEO,
            event_type=event_type,
            screenshot_path=screenshot_path,
            source_title=self.config.target_name,
            sub_context=actual_title,
            progress_current=curr,
            progress_total=total,
            # ocr_text removed
        )
        self.event_received.emit(event)

    def _monitor_loop(self):
        """Clean monitoring loop."""
        last_heartbeat = time.time()
        last_progress_emit = time.time()
        
        self.log_message.emit(f"Searching for: '{self.config.target_name}'...")
        
        while not self._stop_event.is_set():
            try:
                # 1. Ensure Window
                if not self.detector.target_hwnd or not win32gui.IsWindow(self.detector.target_hwnd):
                    if self.detector.find_target_window():
                        self.log_message.emit(f"Found window: {self.config.target_name}")
                        self.state.reset()
                    else:
                        # Fallback: Any PotPlayer?
                        res = self.detector.find_any_potplayer()
                        if res:
                            hwnd = res[0]
                            title = res[1]
                            self.detector.target_hwnd = hwnd
                            self.detector.is_potplayer = True
                            self.log_message.emit(f"Smart Discovery: {title[:20]}...")
                            self.target_switched.emit(title)
                            self.state.reset()
                
                # 2. Smart Switch Check
                should_switch, reason, new_hwnd, new_title = self.detector.check_smart_switch(self.detector.target_hwnd)
                if should_switch:
                    self.detector.target_hwnd = new_hwnd
                    self.detector.is_potplayer = ("PotPlayer" in win32gui.GetClassName(new_hwnd))
                    self.log_message.emit(f"Switched ({reason}): {new_title[:20]}...")
                    self.target_switched.emit(new_title)
                    self.state.reset()

                # 3. Handle Lost/Found Events
                if not self.detector.target_hwnd:
                    if self._ui_target_present:
                        self._ui_target_present = False
                        self._emit_status_event(EventType.TARGET_LOST, "Window Not Found")
                    time.sleep(1)
                    continue
                else:
                    if not self._ui_target_present:
                        self._ui_target_present = True
                        self._emit_status_event(EventType.TARGET_FOUND, "Window Found")

                # 4. Pause Detection
                pause_status = self.state.check_pause_state()
                if pause_status:
                    if pause_status == "paused":
                        self._emit_status_event(EventType.TARGET_LOST, "Paused")
                        self.log_message.emit("Video Paused")
                    else:
                        self._emit_status_event(EventType.TARGET_FOUND, "Resumed")
                        self.log_message.emit("Video Resumed")
                        
                # 5. Heartbeat
                if self.config.enable_snapshot:
                    if time.time() - last_heartbeat >= self.config.interval_seconds:
                        if not self.state.is_paused:
                            self.trigger_snapshot(EventType.HEARTBEAT)
                        last_heartbeat = time.time()

                # 6. Progress UI Update
                if time.time() - last_progress_emit >= 1.0:
                    if not self.state.is_paused:
                        curr, total = self.state.get_progress(self.start_time)
                        title = win32gui.GetWindowText(self.detector.target_hwnd)
                        
                        event = ReviewEvent(
                            event_id=str(uuid.uuid4()),
                            timestamp=datetime.now(),
                            media_type=MediaType.VIDEO,
                            event_type=EventType.PROGRESS_UPDATE,
                            source_title=self.config.target_name,
                            sub_context=title,
                            progress_current=curr,
                            progress_total=total,
                            # ocr_text removed
                        )
                        self.event_received.emit(event)
                    last_progress_emit = time.time()
                    
                time.sleep(0.5)

            except Exception as e:
                if "1400" in str(e): # Invalid Handle
                    self.detector.target_hwnd = None
                else:
                    self.error_occurred.emit(f"Monitor error: {e}")
                time.sleep(1)

    def _emit_status_event(self, etype, msg):
        event = ReviewEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now(),
            media_type=MediaType.VIDEO,
            event_type=etype,
            source_title=self.config.target_name,
            sub_context=msg
            # ocr_text removed
        )
        self.event_received.emit(event)

    def _capture_window(self) -> Optional[str]:
        """Capture screenshot using MSS."""
        hwnd = self.detector.target_hwnd
        if not hwnd or not win32gui.IsWindow(hwnd): return None
        if win32gui.IsIconic(hwnd): return None
        
        try:
            # 1. Default: Use Client Rect for cleanness
            client_rect = win32gui.GetClientRect(hwnd)
            w, h = client_rect[2], client_rect[3]
            pt = win32gui.ClientToScreen(hwnd, (0, 0))
            x, y = pt[0], pt[1]
            
            # 2. PotPlayer Special Handling: Find largest child (Video Area)
            # This avoids capturing the playlist sidebar if it's open
            if self.detector.is_potplayer:
                try:
                    children = []
                    def enum_proc(child, results):
                        if win32gui.IsWindowVisible(child):
                            # Calculate area
                            cr = win32gui.GetClientRect(child)
                            area = cr[2] * cr[3]
                            if area > 0:
                                results.append((area, child))
                    
                    win32gui.EnumChildWindows(hwnd, enum_proc, children)
                    
                    if children:
                        # Find the largest child window (likely the video renderer)
                        best_child = max(children, key=lambda item: item[0])[1]
                        
                        # Use the child's coordinates
                        c_rect = win32gui.GetClientRect(best_child)
                        w, h = c_rect[2], c_rect[3]
                        pt = win32gui.ClientToScreen(best_child, (0, 0))
                        x, y = pt[0], pt[1]
                except Exception:
                    # Fallback to main window client rect if anything goes wrong
                    pass

            if w <= 0 or h <= 0: return None
            
            # Save Path logic
            date_folder = datetime.now().strftime("%Y-%m-%d")
            if self.config.storage_dir:
                save_dir = os.path.join(self.config.storage_dir, date_folder)
            else:
                save_dir = os.path.join("snapshots", self.config.target_name, date_folder)
            
            os.makedirs(save_dir, exist_ok=True)
            ext = getattr(self.config, 'screenshot_format', 'png')
            quality = getattr(self.config, 'screenshot_quality', 100)
            
            now = datetime.now()
            time_str = now.strftime("%H-%M-%S")
            millis = now.strftime("%f")[:3]
            filename = f"{time_str}_{millis}.{ext}"
            filepath = os.path.join(save_dir, filename)
            
            with mss.mss() as sct:
                monitor = {"top": y, "left": x, "width": w, "height": h}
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
                
                return filepath
        except Exception as e:
            print(f"Capture failed: {e}")
            return None
