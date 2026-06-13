from typing import Optional
from src.core.data_models import MediaType
from src.interfaces.media_handler import BaseMediaHandler

class HandlerFactory:
    """
    Factory class to instantiate appropriate MediaHandlers based on MediaType.
    """
    
    @staticmethod
    def get_handler(media_type: str) -> Optional[BaseMediaHandler]:
        """
        Returns a new instance of the specific handler for the given media type.
        """
        if media_type == MediaType.GAME:
            from src.handlers.game_handler import GameHandler
            return GameHandler()
        elif media_type == MediaType.VIDEO:
            from src.handlers.video_handler import VideoHandler
            return VideoHandler()
        elif media_type == MediaType.NOVEL_PC:
            from src.handlers.novel_pc_handler import NovelHandler
            return NovelHandler()
        # elif media_type == MediaType.WEB_VIDEO:
        #     return BilibiliHandler()
        else:
            return None
