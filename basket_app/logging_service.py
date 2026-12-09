import logging

from .config import ACTIVITY_LOG_PATH


class ActivityLogger:
    def __init__(self) -> None:
        self._logger = logging.getLogger("basket_app.activity")
        if not self._logger.handlers:
            ACTIVITY_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(ACTIVITY_LOG_PATH, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            self._logger.addHandler(handler)
            self._logger.setLevel(logging.INFO)

    def record(self, action: str, details: str) -> None:
        self._logger.info("%s: %s", action, details)
