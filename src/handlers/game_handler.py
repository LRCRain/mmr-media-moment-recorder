import threading
import time
import uuid
import os
import logging
import ctypes
from ctypes import wintypes
from typing import Optional
from datetime import datetime

# Disable PaddleOCR model check to speed up startup
os.environ["DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["PADDLEOCR_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["PADDLE_DISABLE_MODEL_SOURCE_CHECK"] = "True"

import mss
import mouse
import win32gui
import win32con
import win32process
# from paddleocr import PaddleOCR # Delayed import

from src.interfaces.media_handler import BaseMediaHandler, HandlerConfig
from src.core.data_models import ReviewEvent, MediaType, EventType

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

import keyboard

class GameHandler(BaseMediaHandler):
    def __init__(self):
        super().__init__()
        self.config: Optional[HandlerConfig] = None
        self.is_running = False
        
        # Threading & Timers
        self._cpm_thread: Optional[threading.Thread] = None
        self._heartbeat_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        
        # State
        self._click_count = 0
        self._last_cpm = 0
        self._ocr_model = None
        self._ocr_lock = threading.Lock() 
        self._keyboard_listener = None
        self._target_present = False
        self._target_exe_basename = None
        self._mouse_hooked = False
        self._mouse_click_handler = None
        self._session_start_time = None
        
    def start_monitoring(self, config: HandlerConfig):
        """Start the monitoring process."""
        if self.is_running:
            logger.warning("Monitoring is already running.")
            return

        self.config = config
        self.is_running = True
        self._stop_event.clear()
        self._target_present = False
        self._target_exe_basename = self._get_target_exe_basename()
        
        logger.info(f"Starting GameHandler for target: {config.target_name}")

        # Initialize OCR if enabled
        if self.config.enable_ocr:
            threading.Thread(target=self._init_ocr, daemon=True).start()

        # Start CPM Monitor
        self._cpm_thread = threading.Thread(target=self._monitor_cpm, daemon=True)
        self._cpm_thread.start()

        # Start Heartbeat/Window Monitor
        self._heartbeat_thread = threading.Thread(target=self._monitor_heartbeat, daemon=True)
        self._heartbeat_thread.start()

        # Setup mouse hook for clicking
        try:
            self._mouse_click_handler = mouse.on_click(self._on_mouse_click)
            self._mouse_hooked = True
        except Exception as e:
            self._mouse_hooked = False
            self._mouse_click_handler = None
            logger.error(f"Failed to hook mouse clicks: {e}")
        
        # Note: Global Hotkeys are now handled by MainWindow via Windows API
        # self._start_keyboard_listener()

    def stop_monitoring(self):
        """Stop the monitoring process."""
        if not self.is_running:
            return
            
        logger.info("Stopping GameHandler...")
        self.is_running = False
        self._stop_event.set()
        
        # Unhook inputs
        if self._mouse_hooked:
            try:
                if self._mouse_click_handler:
                    mouse.unhook(self._mouse_click_handler)
                else:
                    mouse.unhook(self._on_mouse_click)
            except ValueError:
                pass
            except Exception as e:
                logger.error(f"Failed to unhook mouse clicks: {e}")
            finally:
                self._mouse_hooked = False
                self._mouse_click_handler = None
        # keyboard.unhook_all_hotkeys() handled by MainWindow

    def _start_keyboard_listener(self):
        """Listen for global hotkeys."""
        # Using pynput for better compatibility
        def on_activate_high(): self.trigger_snapshot(EventType.HIGHLIGHT)
        def on_activate_low(): self.trigger_snapshot(EventType.LOWLIGHT)
        def on_activate_bored(): self.trigger_snapshot(EventType.BORED)

        # Register hotkeys (Complex Combo: Ctrl+Alt+Shift+F8/F9/F10)
        # Also register F13/F14/F15 for hardware macros
        try:
            # Primary: Complex Combo
            keyboard.add_hotkey('ctrl+alt+shift+f8', on_activate_high)
            keyboard.add_hotkey('ctrl+alt+shift+f9', on_activate_low)
            keyboard.add_hotkey('ctrl+alt+shift+f10', on_activate_bored)
            
            # Secondary: Industrial Standard F13-F15
            keyboard.add_hotkey('f13', on_activate_high)
            keyboard.add_hotkey('f14', on_activate_low)
            keyboard.add_hotkey('f15', on_activate_bored)
            
            logger.info("Global hotkeys registered (Combo + F13-F15).")
        except Exception as e:
            logger.error(f"Failed to register hotkeys: {e}")

    def trigger_snapshot(self, event_type: EventType = EventType.SNAPSHOT):
        """Manually or automatically trigger a snapshot."""
        if not self.is_running:
            return

        # 1. Check if target window is active (Basic check)
        # If triggered by hotkey, user might be in the game.
        # If triggered by timer, we definitely need to check.
        hwnd = self._get_target_window()
        if not hwnd:
            logger.warning(f"Target window '{self.config.target_name}' not found or not active.")
            return

        # Run capture in a separate thread to not block the caller
        threading.Thread(target=self._process_snapshot, args=(hwnd, event_type)).start()

    def get_status(self) -> dict:
        return {
            "status": "running" if self.is_running else "stopped",
            "cpm": self._last_cpm,
            "target": self.config.target_name if self.config else None
        }

    # --- Internal Helpers ---

    def _init_ocr(self):
        """Initialize PaddleOCR in background."""
        # TEMPORARY DISABLE OCR TO PREVENT CRASH
        logger.warning("OCR feature is temporarily disabled by user request.")
        return 
        
        with self._ocr_lock:
            if self._ocr_model is None:
                logger.info("Initializing PaddleOCR...")
                try:
                    from paddleocr import PaddleOCR
                    import paddle.base.libpaddle
                    
                    # Monkey Patch for paddlepaddle-gpu 2.6.2 issue where set_optimization_level is missing
                    # but PaddleX calls it.
                    if not hasattr(paddle.base.libpaddle.AnalysisConfig, 'set_optimization_level'):
                        logger.warning("Applying Monkey Patch for AnalysisConfig.set_optimization_level")
                        paddle.base.libpaddle.AnalysisConfig.set_optimization_level = lambda self, x: None

                    # GPU is available (RTX 3080 Ti detected!), let's use it!
                    # Fix: use_gpu is deprecated/removed in v3, use device='gpu' instead.
                    # Enable mkldnn=False to avoid conflict just in case.
                    # angle_cls=False still good for speed unless user complains about rotated text.
                    try:
                        logger.info("Attempting to initialize PaddleOCR with GPU...")
                        self._ocr_model = PaddleOCR(use_angle_cls=False, lang="ch", device="gpu", enable_mkldnn=False)
                        logger.info("PaddleOCR initialized in GPU mode.")
                    except Exception as e:
                        logger.warning(f"Failed to init GPU OCR: {e}. Fallback to CPU.")
                        self._ocr_model = PaddleOCR(use_angle_cls=False, lang="ch", enable_mkldnn=False)
                        logger.info("PaddleOCR initialized in CPU mode (Fallback).")
                except ImportError:
                    logger.error("PaddleOCR not found. OCR features will be disabled.")
                except Exception as e:
                    logger.error(f"Failed to initialize PaddleOCR: {e}")

    def _on_mouse_click(self):
        """Callback for mouse clicks."""
        if self.is_running:
            self._click_count += 1

    def _monitor_cpm(self):
        """Monitor clicks per minute."""
        while not self._stop_event.is_set():
            # Reset count
            self._click_count = 0
            # Wait for 60 seconds (or until stop)
            if self._stop_event.wait(60):
                break
            
            # Update CPM
            self._last_cpm = self._click_count
            
            # Logic: If CPM > threshold (e.g. 120), we might want to flag the NEXT event or emit a special event.
            # The requirement says: "If CPM > 120... in the generated Heartbeat Event mark is_skipping=True"
            # So we just store _last_cpm and use it when generating events.
            if self._last_cpm > 120:
                logger.info(f"High CPM detected: {self._last_cpm} (Skipping?)")

    def _monitor_heartbeat(self):
        """Periodic check for heartbeat snapshots."""
        
        self.log_message.emit(f"Searching for game window: '{self.config.target_name}'...")

        check_interval_seconds = 1.0
        next_snapshot_at = time.monotonic() + float(self.config.interval_seconds)

        while not self._stop_event.is_set():
            if self._stop_event.wait(check_interval_seconds):
                break

            try:
                hwnd = self._get_target_window()
            except Exception as e:
                logger.error(f"Heartbeat window scan failed: {e}")
                time.sleep(0.5)
                continue

            if not hwnd:
                if self._target_present:
                    self._target_present = False
                    self._emit_target_event(EventType.TARGET_LOST)
                    self.log_message.emit("⚠️ 游戏窗口已关闭/丢失，暂停计时并等待重新连接...")
                continue

            if not self._target_present:
                self._target_present = True
                self._emit_target_event(EventType.TARGET_FOUND, hwnd=hwnd)
                self._session_start_time = time.monotonic()
                self.log_message.emit("✅ 游戏窗口已重新连接")
                next_snapshot_at = time.monotonic() + float(self.config.interval_seconds)

            now = time.monotonic()
            if now < next_snapshot_at:
                continue

            if self._is_hwnd_foreground(hwnd):
                self.trigger_snapshot(EventType.HEARTBEAT)
                try:
                    title = win32gui.GetWindowText(hwnd)
                except Exception:
                    title = self.config.target_name
                self.log_message.emit(f"Game active: {title} (CPM: {self._last_cpm})")
                next_snapshot_at = now + float(self.config.interval_seconds)

    def _get_target_window(self):
        """Find the best window handle for the target."""
        
        # Priority:
        # 1. Matches EXE and Title (Score: 3)
        # 2. Matches EXE only (Score: 2)
        # 3. Matches Title only (Score: 1)
        
        candidates = []
        
        def callback(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return True
                
            score = self._score_hwnd_target(hwnd)
            if score > 0:
                candidates.append((score, hwnd))
            return True

        try:
            win32gui.EnumWindows(callback, None)
        except Exception as e:
            logger.error(f"EnumWindows failed: {e}")
            return None
            
        if not candidates:
            return None
            
        # Sort by score descending
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    def _score_hwnd_target(self, hwnd) -> int:
        """Calculate match score for a window."""
        try:
            if not self.config:
                return 0

            exe_match = False
            title_match = False
            
            # Check Title
            title = win32gui.GetWindowText(hwnd) or ""
            if title and self.config.target_name and self.config.target_name.lower() in title.lower():
                title_match = True

            # Check EXE
            if self._target_exe_basename:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                proc_path = self._get_process_image_path(pid)
                if proc_path and os.path.basename(proc_path).lower() == self._target_exe_basename:
                    exe_match = True

            if exe_match and title_match:
                return 3
            if exe_match:
                return 2
            if title_match:
                # If we have an EXE target defined but this window ONLY matches title,
                # it's a weak match (e.g. Browser showing wiki).
                # But if no EXE target defined, it's a strong match.
                if self._target_exe_basename:
                    return 1
                return 3 # Strong match if no EXE constraint
            
            return 0
        except Exception:
            return 0


    def _get_target_exe_basename(self) -> Optional[str]:
        if not self.config or not self.config.target_path:
            return None
        try:
            base = os.path.basename(self.config.target_path)
            if base.lower().endswith(".exe"):
                return base.lower()
        except Exception:
            return None
        return None

    def _get_process_image_path(self, pid: int) -> Optional[str]:
        try:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return None
            try:
                buf_len = wintypes.DWORD(260)
                buf = ctypes.create_unicode_buffer(buf_len.value)
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
                    return buf.value
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return None
        return None

    def _is_hwnd_target(self, hwnd) -> bool:
        try:
            if not self.config:
                return False

            if self._target_exe_basename:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                proc_path = self._get_process_image_path(pid)
                if proc_path and os.path.basename(proc_path).lower() == self._target_exe_basename:
                    return True

                title = win32gui.GetWindowText(hwnd) or ""
                if title and self.config.target_name and self.config.target_name.lower() in title.lower():
                    return True
                return False

            title = win32gui.GetWindowText(hwnd) or ""
            if not title:
                return False
            return self.config.target_name.lower() in title.lower()
        except Exception:
            return False

    def _is_hwnd_foreground(self, hwnd) -> bool:
        try:
            return hwnd == win32gui.GetForegroundWindow()
        except Exception:
            return False

    def _emit_target_event(self, event_type: EventType, hwnd=None):
        try:
            source_title = self.config.target_name if self.config else "Unknown"
            if hwnd:
                try:
                    title = win32gui.GetWindowText(hwnd)
                    if title:
                        source_title = title
                except Exception:
                    pass

            event = ReviewEvent(
                event_id=str(uuid.uuid4()),
                timestamp=datetime.now(),
                media_type=MediaType.GAME,
                event_type=event_type,
                screenshot_path=None,
                ocr_text=None,
                source_title=source_title,
                process_name=self.config.target_path if self.config else None,
                progress_current=None,
                user_comment=None
            )
            self.event_received.emit(event)
        except Exception as e:
            logger.error(f"Failed to emit {event_type}: {e}")

    def _is_window_active(self, target_name: str) -> bool:
        try:
            hwnd = win32gui.GetForegroundWindow()
            title = win32gui.GetWindowText(hwnd)
            return target_name.lower() in title.lower()
        except Exception:
            return False

    def _process_snapshot(self, hwnd, event_type: EventType):
        """Execute screenshot and OCR."""
        try:
            # 1. Get Window Rect (Optimized for Client Area)
            if not win32gui.IsWindow(hwnd):
                return
            if win32gui.IsIconic(hwnd):
                logger.warning("Game window is minimized, skipping snapshot.")
                return

            # Use GetClientRect to avoid title bar and borders
            client_rect = win32gui.GetClientRect(hwnd)
            # client_rect is (0, 0, width, height)
            w, h = client_rect[2], client_rect[3]
            
            # Convert client (0,0) to screen coordinates
            pt = win32gui.ClientToScreen(hwnd, (0, 0))
            x, y = pt[0], pt[1]
            
            if w <= 0 or h <= 0:
                return

            # MSS Monitor definition
            monitor = {"top": y, "left": x, "width": w, "height": h}
            
            # Generate Filename
            timestamp = datetime.now()
            
            # Structured Path: 
            # If storage_dir is set (project specific): {storage_dir}/{date}/
            # Else (legacy/global): snapshots/{project_name}/{date}/
            date_folder = timestamp.strftime("%Y-%m-%d")
            
            if hasattr(self.config, 'storage_dir') and self.config.storage_dir:
                save_dir = os.path.join(self.config.storage_dir, date_folder)
            else:
                project_folder = self.config.project_name if hasattr(self.config, 'project_name') else self.config.target_name
                save_dir = os.path.join("snapshots", project_folder, date_folder)
            
            os.makedirs(save_dir, exist_ok=True)
            
            # Filename: {HH-MM-SS}_{millis}.{ext}
            ext = getattr(self.config, 'screenshot_format', 'png')
            quality = getattr(self.config, 'screenshot_quality', 100)
            
            time_str = timestamp.strftime("%H-%M-%S")
            millis = timestamp.strftime("%f")[:3]
            filename = f"{time_str}_{millis}.{ext}"
            filepath = os.path.join(save_dir, filename)

            # 2. Capture
            with mss.mss() as sct:
                sct_img = sct.grab(monitor)
                
                if ext == 'jpg':
                    try:
                        from PIL import Image
                        # mss produces BGRA/BGRX bytes in sct_img.bgra
                        # Convert to RGB for JPEG
                        img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
                        img.save(filepath, quality=quality)
                    except ImportError:
                        logger.error("PIL not found, falling back to PNG")
                        mss.tools.to_png(sct_img.rgb, sct_img.size, output=filepath)
                    except Exception as e:
                        logger.error(f"Failed to save JPG: {e}, falling back to PNG")
                        filepath = filepath.replace('.jpg', '.png')
                        mss.tools.to_png(sct_img.rgb, sct_img.size, output=filepath)
                else:
                    mss.tools.to_png(sct_img.rgb, sct_img.size, output=filepath)

            # 3. OCR (if enabled and model ready)
            ocr_text = ""
            if self.config.enable_ocr and self._ocr_model:
                # PaddleOCR expects path or numpy array
                # Fix: removed cls=True to avoid "unexpected keyword argument 'cls'" error in some versions
                # use_angle_cls=True is already set in __init__
                
                # Performance & Accuracy Tweak:
                # Direct file OCR is slow and may miss small text. 
                # Ideally we should resize image here, but for now let's trust PaddleOCR's internal resizing
                # or maybe we can pass 'det_limit_side_len' to speed up detection? Default is 960.
                # Reducing it might speed up but lower accuracy.
                
                result = self._ocr_model.ocr(filepath)
                # Result format: [[[[x1,y1],[x2,y2]...], ("text", confidence)], ...]
                if result and result[0]:
                    # Filter: Confidence > 0.6 and length > 1 (unless it's Chinese/Symbol)
                    valid_texts = []
                    for line in result[0]:
                        text, confidence = line[1]
                        if confidence < 0.6:
                            continue
                        # Filter single latin characters which are usually noise (n, a, o, t, e...)
                        if len(text) == 1 and text.isascii():
                            continue
                        valid_texts.append(text)
                    ocr_text = "\n".join(valid_texts)

            # 4. Construct Event
            
            # Calculate Duration
            duration = 0.0
            if self._session_start_time:
                duration = time.monotonic() - self._session_start_time
            
            # Context Info
            cpm_info = f"CPM: {self._last_cpm}"
            if self._last_cpm > 120:
                cpm_info += " (Skipping)"
            
            source_title = self.config.target_name
            try:
                title = win32gui.GetWindowText(hwnd)
                if title:
                    source_title = title
            except Exception:
                pass

            event = ReviewEvent(
                event_id=str(uuid.uuid4()),
                timestamp=timestamp,
                media_type=MediaType.GAME,
                event_type=event_type,
                screenshot_path=filepath,
                ocr_text=ocr_text,
                source_title=source_title,
                sub_context=cpm_info, # Store CPM in sub_context
                process_name=self.config.target_path, 
                progress_current=duration, # Store actual duration
                user_comment=None # Keep comment clean for user notes
            )

            # 5. Emit Signal
            self.event_received.emit(event)
            logger.info(f"Event emitted: {event_type} (CPM: {self._last_cpm})")

        except Exception as e:
            logger.error(f"Snapshot failed: {e}")
            self.error_occurred.emit(str(e))
