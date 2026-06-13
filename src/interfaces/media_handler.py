from abc import ABC, abstractmethod
from PySide6.QtCore import QObject, Signal
from src.core.data_models import ReviewEvent, HandlerConfig

class BaseMediaHandler(QObject):
    """
    The Holy Interface that all Media Handlers MUST obey.
    Inherits from QObject to support Signals.
    Note: We don't inherit from ABC to avoid metaclass conflict with QObject (Shiboken).
    """
    
    # Signal to emit when a new event occurs (Snapshot, Highlight, etc.)
    # The UI or Core Logic will connect to this signal.
    event_received = Signal(ReviewEvent)
    
    # Signal to emit when an error occurs
    error_occurred = Signal(str)

    # Signal to emit general log messages to the UI
    log_message = Signal(str)
    
    def __init__(self):
        super().__init__()
        self.is_running = False
        self.config: HandlerConfig = None

    @abstractmethod
    def start_monitoring(self, config: HandlerConfig):
        """
        Start the monitoring process.
        Should start a background thread or timer.
        """
        pass

    @abstractmethod
    def stop_monitoring(self):
        """
        Stop the monitoring process safely.
        """
        pass

    @abstractmethod
    def trigger_snapshot(self, event_type="snapshot"):
        """
        Manually trigger a snapshot/record event.
        Called when user presses Global Hotkeys (F1/F2/F3).
        """
        pass
        
    @abstractmethod
    def get_status(self) -> dict:
        """
        Return current status (e.g., {'status': 'running', 'fps': 60})
        """
        pass
