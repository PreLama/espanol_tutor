"""Ошибки tutor: одна русская строка и код выхода (дизайн 5.5)."""

BAD_CALL = 10   # вызов неверен
REFUSED = 11    # отказ по данным или замку
INSTALL = 12    # установка или версия
INTERNAL = 13   # внутренняя ошибка


class TutorError(Exception):
    def __init__(self, code: int, line: str):
        super().__init__(line)
        self.code = code
        self.line = line
