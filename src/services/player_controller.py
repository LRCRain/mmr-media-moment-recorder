import win32gui
import win32con
import os
import subprocess
from datetime import timedelta
from typing import Optional

class PlayerController:
    """
    Service for controlling external media players (PotPlayer, etc.)
    Abstracts Windows API calls and command line interactions.
    """
    
    # PotPlayer API Constants
    POT_WM_USER = 0x0400
    POT_CMD_PLAY_STATUS = 0x5006  # 0:Stopped, 1:Paused, 2:Running
    POT_CMD_CUR_TIME = 0x5004     # ms (Current Time)
    POT_CMD_TOT_TIME = 0x5002     # ms
    POT_CMD_SET_CUR_TIME = 0x5005 # ms (Seek)
    
    @staticmethod
    def get_potplayer_hwnd() -> Optional[int]:
        """Find active PotPlayer window handle."""
        hwnd = win32gui.FindWindow("PotPlayer64", None)
        if not hwnd:
            hwnd = win32gui.FindWindow("PotPlayer", None)
        return hwnd if hwnd and win32gui.IsWindow(hwnd) else None

    @staticmethod
    def seek_potplayer(target_seconds: float, video_path: str = None) -> bool:
        """
        Seek PotPlayer to specific time.
        If PotPlayer is running and matches the video, send message.
        If not, launch a new process with seek argument.
        """
        target_ms = int(target_seconds * 1000)
        hwnd = PlayerController.get_potplayer_hwnd()
        
        # 1. Try IPC if running
        if hwnd:
            # Check if it's the same video (heuristic via title)
            if video_path:
                title = win32gui.GetWindowText(hwnd)
                filename = os.path.basename(video_path)
                if filename.lower() in title.lower():
                    try:
                        win32gui.SendMessage(hwnd, PlayerController.POT_WM_USER, PlayerController.POT_CMD_SET_CUR_TIME, target_ms)
                        
                        # Bring to front
                        if win32gui.IsIconic(hwnd):
                            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                        win32gui.SetForegroundWindow(hwnd)
                        return True
                    except Exception as e:
                        print(f"PotPlayer IPC failed: {e}")

        # 2. Launch new process
        if not video_path or not os.path.exists(video_path):
            return False
            
        return PlayerController.launch_potplayer(video_path, target_ms)

    @staticmethod
    def launch_potplayer(video_path: str, start_ms: int = 0) -> bool:
        """Launch PotPlayer process with video and optional start time."""
        pot_paths = [
            r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini64.exe",
            r"C:\Program Files (x86)\DAUM\PotPlayer\PotPlayerMini64.exe",
            r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini.exe",
        ]
        
        pot_exe = None
        for p in pot_paths:
            if os.path.exists(p):
                pot_exe = p
                break
                
        if not pot_exe:
            # Fallback to system default
            try:
                os.startfile(video_path)
                return True
            except:
                return False

        # Construct command
        # /seek=HH:MM:SS.mmm
        td = timedelta(milliseconds=start_ms)
        total_seconds = int(td.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        millis = start_ms % 1000
        
        time_str = f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"
        cmd = [pot_exe, video_path, f"/seek={time_str}"]
        
        try:
            subprocess.Popen(cmd)
            return True
        except Exception as e:
            print(f"Failed to launch PotPlayer: {e}")
            return False

    @staticmethod
    def get_playback_status(hwnd: int) -> tuple[int, int, int]:
        """
        Get (status, current_ms, total_ms) from PotPlayer window.
        Status: 0=Stopped, 1=Paused, 2=Running
        Returns (-1, 0, 0) on failure.
        """
        try:
            # 1. Status
            _, status = win32gui.SendMessageTimeout(
                hwnd, PlayerController.POT_WM_USER, PlayerController.POT_CMD_PLAY_STATUS, 0,
                win32con.SMTO_ABORTIFHUNG, 200
            )
            
            # 2. Current Time
            _, curr_ms = win32gui.SendMessageTimeout(
                hwnd, PlayerController.POT_WM_USER, PlayerController.POT_CMD_CUR_TIME, 0,
                win32con.SMTO_ABORTIFHUNG, 200
            )
            
            # 3. Total Time
            _, total_ms = win32gui.SendMessageTimeout(
                hwnd, PlayerController.POT_WM_USER, PlayerController.POT_CMD_TOT_TIME, 0,
                win32con.SMTO_ABORTIFHUNG, 200
            )
            
            return status, curr_ms, total_ms
        except Exception:
            return -1, 0, 0
