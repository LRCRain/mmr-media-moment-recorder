from enum import Enum
from pydantic import BaseModel, Field
from typing import Optional, Any
from datetime import datetime

class MediaType(str, Enum):
    GAME = "game"
    VIDEO = "video"
    WEB_VIDEO = "web_video"
    NOVEL_PC = "novel_pc"
    NOVEL_MOBILE = "novel_mobile"

class EventType(str, Enum):
    HIGHLIGHT = "highlight"   # F1
    LOWLIGHT = "lowlight"     # F2
    BORED = "bored"           # F3
    SNAPSHOT = "snapshot"     # Auto/Manual snapshot
    HEARTBEAT = "heartbeat"   # Periodic check
    TEXT_UPDATE = "text_update" # For novels
    PROGRESS_UPDATE = "progress_update" # UI Timer Update
    TARGET_LOST = "target_lost" # Target window closed/lost
    TARGET_FOUND = "target_found" # Target window reconnected/found

class ReviewEvent(BaseModel):
    """Standard Data Packet for all media events"""
    event_id: str = Field(..., description="Unique UUID for this event")
    timestamp: datetime = Field(default_factory=datetime.now)
    media_type: MediaType
    event_type: EventType
    
    # Content
    screenshot_path: Optional[str] = None
    ocr_text: Optional[str] = None
    
    # Metadata (Context)
    source_title: str = Field(..., description="Window title or File name")
    sub_context: Optional[str] = Field(None, description="Sub-context like Episode Name, Chapter Name, Level Name")
    url: Optional[str] = Field(None, description="URL for web content")
    process_name: Optional[str] = None
    
    # Specific Data
    progress_current: Optional[float] = None # Seconds for video, Line no/Percentage for novel
    progress_total: Optional[float] = None
    
    # User Input
    user_comment: Optional[str] = None
    
    class Config:
        use_enum_values = True

class HandlerConfig(BaseModel):
    """Configuration passed to start_monitoring"""
    project_name: str # Name of the project (for folder organization)
    target_path: str # Exe path, Video file path, or TXT path
    target_name: str # Window title to look for
    interval_seconds: int = 60
    enable_ocr: bool = True
    enable_snapshot: bool = True
    episode_filenames: list[str] = [] # List of filenames to match for multi-episode support
    storage_dir: Optional[str] = None # Custom directory for saving media files (e.g. inside project folder)
    screenshot_format: str = "png" # "png" or "jpg"
    screenshot_quality: int = 100 # 1-100, only used for jpg
