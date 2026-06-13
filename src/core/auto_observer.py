from PySide6.QtCore import QTimer, QObject, Signal
import win32gui
import win32process
import os
import ctypes
from ctypes import wintypes
from typing import Optional

class AutoObserver(QObject):
    """
    Background worker that checks if any project's target window is active.
    This is now a standalone service managed by MainWindow.
    """
    project_detected = Signal(str) # Emits project_path found
    
    def __init__(self):
        super().__init__()
        self.timer = QTimer()
        self.timer.timeout.connect(self.check_windows)
        self.active = False
        self.projects_cache = []
        self.interval_ms = 5000
        
    def start(self):
        if self.active:
            self.timer.setInterval(self.interval_ms)
            return
        self.active = True
        # projects_cache should be set via set_projects
        self.timer.start(self.interval_ms)
        
    def stop(self):
        self.active = False
        self.timer.stop()

    def set_interval_ms(self, interval_ms: int):
        self.interval_ms = max(200, int(interval_ms))
        if self.active:
            self.timer.setInterval(self.interval_ms)
        
    def set_projects(self, projects: list):
        """Update the list of projects to monitor"""
        self.projects_cache = projects
        
    def refresh_cache(self):
        # Deprecated: handled by set_projects from MainWindow
        pass
        
    def check_windows(self):
        if not self.active: return
        
        # We need to find if any configured target_name matches open windows
        # Note: This is simple exact/partial matching.
        
        pid_cache: dict[int, str] = {}

        def get_process_basename(hwnd) -> Optional[str]:
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid in pid_cache:
                    return pid_cache[pid]

                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if not handle:
                    return None
                try:
                    buf_len = wintypes.DWORD(260)
                    buf = ctypes.create_unicode_buffer(buf_len.value)
                    if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
                        base = os.path.basename(buf.value).lower()
                        pid_cache[pid] = base
                        return base
                finally:
                    ctypes.windll.kernel32.CloseHandle(handle)
            except Exception:
                return None
            return None

        def callback(hwnd, found_projects):
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).lower()
                if not title: return
                
                for p in self.projects_cache:
                    target_path = (p.target_path or "").lower()
                    if target_path.endswith(".exe"):
                        exe_base = os.path.basename(target_path)
                        proc_base = get_process_basename(hwnd)
                        if proc_base and proc_base == exe_base:
                            found_projects.append(p.id)
                            return

                    # Match by target_name
                    if p.target_name and p.target_name.lower() in title:
                        found_projects.append(p.id)
                        return
                        
                    # Match by episode filenames (if loaded)
                    try:
                        # p is ProjectInfo, has episode_filenames list
                        filenames = getattr(p, 'episode_filenames', [])
                        for fname in filenames:
                            if fname and fname.lower() in title:
                                found_projects.append(p.id)
                                return
                    except:
                        pass
                        
        found = []
        try:
            win32gui.EnumWindows(callback, found)
        except Exception:
            pass
            
        if found:
            # If multiple found, pick the first one? 
            # Or prioritize recently used?
            # For now, just pick the first one and STOP checking to avoid spam.
            self.stop() 
            self.project_detected.emit(found[0])
