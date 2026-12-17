"""Коды выхода tutor, ошибка с одной русской строкой и log.txt (дизайн 5.5)."""
import os
from datetime import datetime, timezone
from pathlib import Path

BAD_CALL = 10   # вызов неверен
REFUSED = 11    # отказ по данным или замку
INSTALL = 12    # установка или версия
INTERNAL = 13   # внутренняя ошибка

DATA_DIR = ".tutor"   # служебная папка в папке ученика
LOG_NAME = "log.txt"
LOG_MAX = 200_000   # байт: больше - остается последняя половина


class TutorError(Exception):
    def __init__(self, code: int, line: str):
        super().__init__(line)
        self.code = code
        self.line = line


def log_path(root: Path) -> Path:
    return root / DATA_DIR / LOG_NAME


def log_failure(root: Path | None, sub: str, code: int, exc: BaseException) -> None:
    import traceback   # здесь: нужен только при сбое, а не каждому вызову
    try:
        if root is None or not (root / DATA_DIR).is_dir():
            return
        frames = [f for f in traceback.extract_tb(exc.__traceback__) if not f.filename.startswith("<")]
        where = f"{os.path.basename(frames[-1].filename)}:{frames[-1].lineno}" if frames else "-:0"
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        kind = getattr(exc, "kind", None)   # вид сбоя AnkiError из закрытого списка; текст исключения не пишем: в нем данные ученика
        log = log_path(root)
        if log.exists() and log.stat().st_size > LOG_MAX:
            tail = log.read_bytes()[-LOG_MAX // 2:]
            log.write_bytes(tail[tail.find(b"\n") + 1:])   # без обрезанной первой строки
        with open(log, "a", encoding="utf-8", newline="") as f:
            f.write(f"{ts} {sub} {code} {type(exc).__name__}{':' + kind if isinstance(kind, str) else ''} {where}\n")
    except OSError:
        pass
