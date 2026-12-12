"""Проверка текстовых полей и ключи поиска и дубликатов (дизайн 5.2, 5.6)."""
import re
import unicodedata

ARTICLES = ("el", "la", "los", "las", "un", "una", "unas", "unos")


class Invalid(Exception):
    def __init__(self, msg: str):
        super().__init__(msg)
        self.msg = msg


def field(value: object, name: str, max_len: int, multiline: bool = False) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{name}: нужен текст")
    # невидимые символы формата (U+200B, U+202E) делали бы одинаковые слова разными
    s = "".join(c for c in unicodedata.normalize("NFC", value) if unicodedata.category(c) != "Cf").strip()
    if not s:
        raise Invalid(f"{name}: пусто")
    for c in s:
        if unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cs") and not (multiline and c == "\n"):
            raise Invalid(f"{name}: недопустимый символ")
    if len(s) > max_len:
        raise Invalid(f"{name}: длиннее {max_len} символов")
    return s


def search_key(s: str) -> str:
    s = unicodedata.normalize("NFC", unicodedata.normalize("NFC", s).casefold())
    return " ".join(s.split())


def dup_key(es: str) -> tuple[str, str | None]:
    s = search_key(es)
    s = re.sub(r"\(\s*[mf]\.?(?:\s*/\s*[mf]\.?)?\s*\)", " ", s)
    s = re.sub(rf"\b(?:{'|'.join(ARTICLES)})\s*/\s*(?:{'|'.join(ARTICLES)})\b", " ", s)   # el/la estudiante
    s = "".join(" " if unicodedata.category(c).startswith("P") else c for c in s)
    words = s.split()
    art = None
    if len(words) > 1 and words[0] in ARTICLES:
        art, words = words[0], words[1:]
    if not words:
        raise Invalid("es: в слове нет букв")
    return " ".join(words), art


def completar(ejemplo: str, es: str) -> str:
    """Пример целиком: ___ заменяется словом (аудит методики, vocab-2)."""
    w = re.sub(r"\s*\([^)]*\)", "", es).split()
    if len(w) > 1 and w[0].casefold() in ARTICLES:   # артикль уже стоит в примере: Compré el ___
        return ejemplo.replace("___", " ".join(w[1:]))
    # без артикля это часто глагол: в примере могла быть личная форма, поэтому словарная форма в скобках
    return ejemplo.replace("___", f"[{' '.join(w)}]")


def slug(es: str) -> str:
    s = unicodedata.normalize("NFKD", search_key(es))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    if not s:
        raise Invalid("es: в названии нужны латинские буквы или цифры")
    return s
