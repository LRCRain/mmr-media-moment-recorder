from fastapi import FastAPI, HTTPException, Body
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Callable
import logging

# Configure Logging
logger = logging.getLogger("HttpServer")

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Callback function to be set by the Handler
# Signature: (data: BilibiliState) -> None
_report_callback: Optional[Callable] = None

class BilibiliState(BaseModel):
    url: str
    title: str
    uploader: Optional[str] = None
    cover: Optional[str] = None
    
    # Progress
    currentTime: float
    duration: float
    paused: bool
    
    # Event Trigger
    trigger: Optional[str] = None # 'heartbeat', 'pause', 'play', 'ended'

def set_report_callback(callback: Callable):
    global _report_callback
    _report_callback = callback

@app.post("/api/report")
async def report_status(state: BilibiliState):
    """
    Receive status report from Browser Extension
    """
    if _report_callback:
        try:
            _report_callback(state)
            return {"status": "ok", "received": True}
        except Exception as e:
            logger.error(f"Error in callback: {e}")
            return {"status": "error", "message": str(e)}
    else:
        return {"status": "ignored", "reason": "No handler connected"}

@app.get("/health")
async def health_check():
    return {"status": "alive"}
