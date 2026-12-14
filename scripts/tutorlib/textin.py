"""Проверка текстовых полей и ключи поиска и дубликатов (дизайн 5.2, 5.6)."""
import re
import unicodedata

ARTICLES = ("el", "la", "los", "las", "un", "una", "unas", "unos")
_ART = "|".join(ARTICLES)
_PARENS = re.compile(r"\([^)]*\)")
# закрытый список помет (род, число, регистр): «banco (asiento)» и «banco (dinero)» - разные слова
_MARCAS = re.compile(r"\(\s*(?:[mf]\.?(?:\s*/\s*[mf]\.?)?|(?:pl|sing|coll?|fam|vulg|inf|form)\.?)\s*\)")
_ART_PAR = re.compile(rf"\b(?:{_ART})\s*/\s*(?:{_ART})\b")
_ART_PAR_INICIO = re.compile(rf"(?:{_ART})\s*/\s*(?:{_ART})\s+", re.IGNORECASE)
_NO_LATIN = re.compile(r"[^a-z0-9]+")
_FORMA = re.compile(r"\{([^{}]+)\}")   # пропуск с формой из примера: yo {llevo las redes sociales}


class Invalid(Exception):
    def __init__(self, msg: str):
        super().__init__(msg)
        self.msg = msg


def field(value: object, name: str, max_len: int, multiline: bool = False) -> str:
    if not isinstance(value, str):
        raise Invalid(f"{name}: нужен текст")
    if multiline:
        value = value.replace("\r\n", "\n")
    # невидимые символы формата (U+200B, U+202E) делали бы одинаковые слова разными; NFC после их удаления, иначе они разрывают сочетания
    s = unicodedata.normalize("NFC", "".join(c for c in value if unicodedata.category(c) != "Cf")).strip()
    if not s:
        raise Invalid(f"{name}: пусто")
    for c in s:
        if unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cs") and not (multiline and c in "\n\t"):
            raise Invalid(f"{name}: недопустимый символ")
    if len(s) > max_len:
        raise Invalid(f"{name}: длиннее {max_len} символов")
    return s


def search_key(s: str) -> str:
    # casefold может нарушить NFC, поэтому нормализация после него
    return " ".join(unicodedata.normalize("NFC", s.casefold()).split())


def clave_forma(f: dict) -> str:
    """Ключ формы глагола: инфинитив, время, лицо. di (decir, imperativo) и di (dar, indefinido) - разные карточки."""
    return "|".join(search_key(x) for x in (f["inf"], f["tiempo"], f.get("persona") or "-"))


def ru_key(s: str) -> str:
    """Ключ русского перевода: ё и е - одно и то же. Для испанских ключей не годится."""
    return search_key(s).replace("ё", "е")


def dup_key(es: str) -> tuple[str, str | None]:
    s = search_key(es)
    s = _MARCAS.sub(" ", s)
    s = _ART_PAR.sub(" ", s)   # el/la estudiante
    s = "".join(" " if unicodedata.category(c).startswith("P") else c for c in s)
    words = s.split()
    art = None
    # shortcut: «un poco» и «poco» по-прежнему одно слово, без словаря устойчивых сочетаний их не отличить от «un libro»; список сочетаний - если ученик на это наткнется
    if len(words) == 2 and words[0] in ARTICLES:   # у фразы («un poco de», «la casa blanca») ключ целиком
        art, words = words[0], words[1:]
    if not words:
        raise Invalid("es: в слове нет букв")
    return " ".join(words), art


def con_forma(ejemplo: str) -> bool:
    """Новый пример: ровно одна форма в {} и без ___ (у ___ форму пришлось бы угадывать)."""
    return len(_FORMA.findall(ejemplo)) == 1 and "___" not in ejemplo


def forma_en(ejemplo: str) -> str | None:
    """Что стоит в пропуске примера; у старого примера с ___ - None."""
    m = _FORMA.search(ejemplo)
    return " ".join(m[1].split()) if m else None


def hueco(ejemplo: str) -> str:
    """Пример с пропуском: форма в {} становится ___."""
    return _FORMA.sub("___", ejemplo)


def completar(ejemplo: str, es: str) -> str:
    """Пример целиком: ___ заменяется словом (аудит методики, vocab-2), {форма} - самой формой."""
    if _FORMA.search(ejemplo):
        return _FORMA.sub(lambda m: " ".join(m[1].split()), ejemplo)
    s = _PARENS.sub("", es).strip()
    if m := _ART_PAR_INICIO.match(s):   # el/la estudiante: артикль уже в примере
        return ejemplo.replace("___", " ".join(s[m.end():].split()))
    w = s.split()
    if len(w) > 1 and w[0].casefold() in ARTICLES:   # артикль уже стоит в примере: Compré el ___
        return ejemplo.replace("___", " ".join(w[1:]))
    # старый пример глагола без формы в {}: личную форму не угадать, поэтому словарная форма в скобках
    return ejemplo.replace("___", f"[{' '.join(w)}]")


def slug(es: str) -> str:
    # ñ - отдельная буква: иначе «año» и «ano» дали бы один id личной темы
    s = unicodedata.normalize("NFKD", search_key(es).replace("ñ", "ny"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = _NO_LATIN.sub("_", s).strip("_")
    if not s:
        raise Invalid("es: в названии нужны латинские буквы или цифры")
    return s
