import re, unicodedata
import pytest
from tutorlib import textin
from tutorlib.textin import Invalid, completar, dup_key, hueco, field, ru_key, search_key, slug
def nfd(s): return unicodedata.normalize("NFD", s)
def test_field_accepts(cfg):
    assert field("  el billete ", "es", cfg.FIELD_MAX) == "el billete"
    assert field(nfd("está"), "es", cfg.FIELD_MAX) == "está"
    assert field(nfd("á" * 200), "es", cfg.FIELD_MAX) == "á" * 200  # лимит считается после NFC
    assert field("línea 1\nlínea 2", "resumen_md", cfg.RESUMEN_MAX, multiline=True) == "línea 1\nlínea 2"
@pytest.mark.parametrize("value, multiline", [
    ("a\nb", False), ("a\ud83db", False), ("a\rb", True), ("a\tb", False), ("a\x00b", True), ("\x1b[31mrojo", False),
    ("a b", True), ("a b", True), ("", False), ("   ", False), (5, False), (None, False), (["x"], False), ("x" * 201, False),
])
def test_field_rejects(cfg, value, multiline):
    with pytest.raises(Invalid) as e: field(value, "es", cfg.FIELD_MAX, multiline)
    assert e.value.msg.startswith("es: ") and re.search("[а-я]", e.value.msg)
def test_field_limit_in_message(cfg):
    field("x" * 3000, "resumen_md", cfg.RESUMEN_MAX, multiline=True)
    with pytest.raises(Invalid) as e: field("x" * 3001, "resumen_md", cfg.RESUMEN_MAX, multiline=True)
    assert "3000" in e.value.msg
def test_search_key():
    assert search_key("  Pretérito   INDEFINIDO ") == "pretérito indefinido"
    assert search_key(nfd("Pretérito")) == search_key("pretérito")
@pytest.mark.parametrize("es, expected", [
    ("el agua (f.)", ("agua", "el")), ("un poco de", ("un poco de", None)), ("la casa blanca", ("la casa blanca", None)),
    ("hola (pl.)", ("hola", None)), ("la casa (coll.)", ("casa", "la")), ("pensar en", ("pensar en", None)), ("¿Qué tal?", ("qué tal", None)),
    ("El Capital", ("capital", "el")), ("la capital", ("capital", "la")), ("unas gafas", ("gafas", "unas")),
    ("el mapa (m.)", ("mapa", "el")), ("banco (asiento)", ("banco asiento", None)), ("el banco (m/f)", ("banco", "el")), ("un poco", ("poco", "un")), ("la", ("la", None)), ("el/la estudiante", ("estudiante", None)),
])
def test_dup_key(es, expected):
    assert dup_key(es) == expected
def test_dup_key_keeps_accents_and_nfc():
    assert dup_key("está") != dup_key("esta") and dup_key("año") == ("año", None)
    assert dup_key(nfd("el año")) == dup_key("el año")
    with pytest.raises(Invalid): dup_key("(f.)")
@pytest.mark.parametrize("es, s", [
    ("Pretérito pluscuamperfecto", "preterito_pluscuamperfecto"), ("¿Por qué / porque?", "por_que_porque"),
    ("Señales de tráfico", "senyales_de_trafico"), (nfd("Señales de tráfico"), "senyales_de_trafico"),
    ("pingüino", "pinguino"),
])
def test_slug(es, s):
    assert slug(es) == s and slug(s) == s
def test_slug_needs_latin():
    with pytest.raises(Invalid): slug("условные предложения")
def test_field_multiline_tab_y_crlf():
    assert field("a\tb\r\nc", "r", 50, multiline=True) == "a\tb\nc"
def test_field_quita_formato_antes_de_nfc():
    s = field("e\u200d\u0301", "es", 50)   # U+200D entre letra y acento
    assert s == "\u00e9" and unicodedata.is_normalized("NFC", s)
def test_ru_key_pliega_yo_solo_en_ruso():
    assert ru_key("\u0415\u043b\u043a\u0430") == ru_key("\u0451\u043b\u043a\u0430")
    assert search_key("\u0451") != search_key("\u0435")
def test_slug_distingue_enie():
    assert slug("año") != slug("ano") and slug("año") == "anyo"
def test_completar_el_la():
    assert completar("Vi a ___.", "el/la estudiante") == "Vi a estudiante."
    assert completar("Vi a ___.", "el / la estudiante (m/f)") == "Vi a estudiante."


def test_completar_forma_en_llaves():
    assert completar("En mi empresa yo {llevo las redes sociales}.", "llevar las redes sociales") == \
        "En mi empresa yo llevo las redes sociales."
    assert completar("{Llevo} dos años estudiando español.", "llevar + tiempo + gerundio") == \
        "Llevo dos años estudiando español."
    assert hueco("{Llevo} dos años estudiando español.") == "___ dos años estudiando español."


def test_genero_y_sin_articulo():
    assert [textin.genero(x) for x in ("El día", "la mano", "el/la estudiante", "los ojos", "una casa", "mapa")] == \
        ["el", "la", None, None, None, None]
    assert [textin.sin_articulo(x) for x in ("el mapa (m.)", "la mano", "mapa")] == ["mapa", "mano", "mapa"]
