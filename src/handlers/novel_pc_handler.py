import os
import time
import uuid
import chardet
from datetime import datetime
from typing import Optional, List

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src.interfaces.media_handler import BaseMediaHandler
from src.core.data_models import ReviewEvent, MediaType, EventType, HandlerConfig
from src.ui.reader_window import ReaderWindow

class NovelHandler(BaseMediaHandler):
    """
    Handles local TXT novel reading.
    Includes a built-in Reader UI.
    """
    
    PAGE_SIZE_BYTES = 1024 * 2  # ~2KB per page
    
    def __init__(self):
        super().__init__()
        self.reader_window: Optional[ReaderWindow] = None
        self.file_handle = None
        self.file_size = 0
        self.encoding = 'utf-8'
        self.current_offset = 0
        self.page_offsets: List[int] = [0] # History of offsets for "Previous" button
        self.page_start_time = 0.0
        
        # To keep track of window lifecycle
        self._is_window_open = False

    def start_monitoring(self, config: HandlerConfig):
        """
        Launches the Reader Window and loads the file.
        """
        self.config = config
        self.is_running = True
        
        if not os.path.exists(config.target_path):
            self.error_occurred.emit(f"File not found: {config.target_path}")
            return

        try:
            # 1. Detect Encoding
            self.encoding = self._detect_encoding(config.target_path)
            
            # 2. Open File
            self.file_handle = open(config.target_path, 'rb')
            self.file_handle.seek(0, os.SEEK_END)
            self.file_size = self.file_handle.tell()
            self.file_handle.seek(0)
            
            # 3. Setup UI
            # Note: In a real app, ensure QApplication exists. 
            # If this is called from main.py which has QApplication, we are good.
            self.reader_window = ReaderWindow(title=f"Review Reader - {os.path.basename(config.target_path)}")
            self.reader_window.next_page_requested.connect(self.next_page)
            self.reader_window.prev_page_requested.connect(self.prev_page)
            self.reader_window.close_requested.connect(self.stop_monitoring)
            
            self.reader_window.show()
            self._is_window_open = True
            
            # 4. Load first page
            self._load_page(0)
            
        except Exception as e:
            self.error_occurred.emit(f"Failed to start novel handler: {str(e)}")
            self.stop_monitoring()

    def stop_monitoring(self):
        """
        Cleanup resources.
        """
        self.is_running = False
        if self.file_handle:
            self.file_handle.close()
            self.file_handle = None
            
        if self.reader_window and self._is_window_open:
            self.reader_window.close()
            self._is_window_open = False

    def trigger_snapshot(self, event_type="snapshot"):
        """
        Capture current text state.
        """
        if not self.is_running or not self.file_handle:
            return

        # Get current text from window or cache
        text = self.reader_window.text_area.toPlainText() if self.reader_window else ""
        
        event = ReviewEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now(),
            media_type=MediaType.NOVEL_PC,
            event_type=EventType(event_type) if event_type in EventType._value2member_map_ else EventType.SNAPSHOT,
            source_title=os.path.basename(self.config.target_path),
            ocr_text=text[:500], # Preview
            progress_current=self.current_offset,
            progress_total=self.file_size
        )
        self.event_received.emit(event)

    def get_status(self) -> dict:
        return {
            "status": "running" if self.is_running else "stopped",
            "file": self.config.target_path if self.config else None,
            "progress": f"{self.current_offset}/{self.file_size}"
        }

    # --- Internal Logic ---

    def _detect_encoding(self, path):
        with open(path, 'rb') as f:
            raw = f.read(10000)
        result = chardet.detect(raw)
        return result['encoding'] or 'utf-8'

    def _load_page(self, offset):
        """
        Reads a chunk from the file, decoding safely.
        Updates the UI and Internal State.
        """
        if not self.file_handle:
            return

        self.file_handle.seek(offset)
        buffer = self.file_handle.read(self.PAGE_SIZE_BYTES)
        
        if not buffer:
            return # End of file
        
        # Handle multi-byte split at the end
        text = ""
        valid_bytes = 0
        
        # Try decoding, reducing length if necessary
        for i in range(len(buffer), 0, -1):
            try:
                chunk = buffer[:i]
                text = chunk.decode(self.encoding)
                valid_bytes = i
                break
            except UnicodeDecodeError:
                continue
        
        if not text:
            # Should not happen unless file is garbage or wrong encoding
            text = "<Error decoding text>"
            valid_bytes = len(buffer)

        self.current_offset = offset
        self.current_page_bytes = valid_bytes
        
        # Update UI
        progress = (offset / self.file_size) * 100 if self.file_size > 0 else 0
        self.reader_window.set_content(
            os.path.basename(self.config.target_path),
            text,
            progress
        )
        
        # Reset timer for heatmap
        self.page_start_time = time.time()

    def next_page(self):
        """
        Go to next chunk.
        """
        new_offset = self.current_offset + self.current_page_bytes
        if new_offset >= self.file_size:
            return # EOF
            
        self._record_page_event()
        
        self.page_offsets.append(new_offset)
        self._load_page(new_offset)

    def prev_page(self):
        """
        Go to previous chunk using history.
        """
        if len(self.page_offsets) <= 1:
            return # Already at start
            
        self._record_page_event() # Also record "read time" even if going back
        
        self.page_offsets.pop()
        prev_offset = self.page_offsets[-1]
        self._load_page(prev_offset)

    def _record_page_event(self):
        """
        Calculate duration and emit TEXT_UPDATE event.
        """
        duration = time.time() - self.page_start_time
        
        # Logic from requirements
        if duration < 1.0:
            user_comment = "Skipped (Fast)"
        elif duration > 300: # 5 mins
            user_comment = "Idle (Timeout)"
            duration = 300 # Cap it
        else:
            user_comment = None

        text_preview = self.reader_window.text_area.toPlainText()[:200]
        
        event = ReviewEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now(),
            media_type=MediaType.NOVEL_PC,
            event_type=EventType.TEXT_UPDATE,
            source_title=os.path.basename(self.config.target_path),
            ocr_text=text_preview,
            progress_current=self.current_offset,
            progress_total=self.file_size,
            user_comment=user_comment
        )
        # We could add duration to metadata if DataModel supports it, 
        # but for now we rely on timestamps between events or user_comment.
        
        self.event_received.emit(event)
