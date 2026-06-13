from PySide6.QtCore import QObject, Signal, Slot
import logging
from src.core.database import save_event, update_project_stats
from src.core.data_models import ReviewEvent

logger = logging.getLogger("DbWorker")

class DbWorker(QObject):
    """
    Worker for handling database operations in a separate thread.
    Prevents UI freezing during SQLite writes.
    """
    event_saved = Signal(object) # Emits the saved log object back to UI
    error_occurred = Signal(str)

    def __init__(self):
        super().__init__()

    @Slot(int, object)
    def save_event(self, project_id: int, event: ReviewEvent):
        """
        Save event to database asynchronously.
        Args:
            project_id: Project ID
            event: ReviewEvent object
        """
        # Skip high-frequency progress updates to avoid spamming DB
        # Note: Logic moved here from UI thread to reduce signal traffic? 
        # Actually, filtering at source (UI/Handler) is better to reduce signal overhead.
        # But for safety, we check here too or assume caller filters.
        if event.event_type == "progress_update":
            return

        try:
            saved_log = save_event(project_id, event)
            logger.debug(f"Async saved event {event.event_type} for project {project_id}")
            self.event_saved.emit(saved_log)
        except Exception as e:
            logger.error(f"Async DB Save Error: {e}")
            self.error_occurred.emit(str(e))

    @Slot(int, float)
    def update_duration(self, project_id: int, delta: float):
        """
        Update project duration stats asynchronously.
        """
        try:
            update_project_stats(project_id, duration_delta=delta)
            logger.debug(f"Async updated duration for project {project_id} by {delta}s")
        except Exception as e:
            logger.error(f"Async Duration Update Error: {e}")
            self.error_occurred.emit(str(e))
