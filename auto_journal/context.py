"""应用上下文：配置、数据库、运行态。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .db import Database
from .runtime import RuntimeState
from .utils import get_logger, setup_logging


@dataclass
class AppContext:
    root: Path
    config: Config
    db: Database
    runtime: RuntimeState = field(default_factory=RuntimeState)

    @classmethod
    def build(cls, root: str | Path | None = None) -> "AppContext":
        if root:
            root_path = Path(root).resolve()
        else:
            env_home = os.environ.get("AUTO_JOURNAL_HOME", "").strip()
            cwd = Path.cwd()
            if env_home:
                root_path = Path(env_home).resolve()
            elif (cwd / "auto_journal").is_dir() or (cwd / "config.json").exists():
                root_path = cwd
            else:
                root_path = Path.home() / "FushengJournal"
        config = Config.load(root_path)
        setup_logging(config.logs_dir)
        logger = get_logger("context")
        logger.info("载入配置：%s", config.path)
        db = Database(config.db_path)
        return cls(root=root_path, config=config, db=db)

    @property
    def logger(self):
        return get_logger("context")

    def shutdown(self) -> None:
        self.runtime.stop()
        try:
            self.db.close()
        except Exception:
            pass
