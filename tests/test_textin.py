import re, unicodedata
import pytest
from tutorlib.textin import Invalid, dup_key, field, search_key, slug
def nfd(s): return unicodedata.normalize("NFD", s)
def test_field_accepts(cfg):
    assert field("  el billete ", "es", cfg.FIELD_MAX) == "el billete"
    assert field(nfd("está"), "es", cfg.FIELD_MAX) == "está"
    assert field(nfd("á" * 200), "es", cfg.FIELD_MAX) == "á" * 200  # лимит считается после NFC
    assert field("línea 1\nlínea 2", "resumen_md", cfg.RESUMEN_MAX, multiline=True) == "línea 1\nlínea 2"
@pytest.mark.parametrize("value, multiline", [
    ("a\nb", False), ("a\ud83db", False), ("a\rb", True), ("a\tb", True), ("a\x00b", True), ("\x1b[31mrojo", False),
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
    ("el agua (f.)", ("agua", "el")), ("pensar en", ("pensar en", None)), ("¿Qué tal?", ("qué tal", None)),
    ("El Capital", ("capital", "el")), ("la capital", ("capital", "la")), ("unas gafas", ("gafas", "unas")),
    ("el mapa (m.)", ("mapa", "el")), ("la", ("la", None)), ("el/la estudiante", ("estudiante", None)),
])
def test_dup_key(es, expected):
    assert dup_key(es) == expected
def test_dup_key_keeps_accents_and_nfc():
    assert dup_key("está") != dup_key("esta") and dup_key("año") == ("año", None)
    assert dup_key(nfd("el año")) == dup_key("el año")
    with pytest.raises(Invalid): dup_key("(f.)")
@pytest.mark.parametrize("es, s", [
    ("Pretérito pluscuamperfecto", "preterito_pluscuamperfecto"), ("¿Por qué / porque?", "por_que_porque"),
    ("Señales de tráfico", "senales_de_trafico"), (nfd("Señales de tráfico"), "senales_de_trafico"),
    ("pingüino", "pinguino"),
])
def test_slug(es, s):
    assert slug(es) == s and slug(s) == s
def test_slug_needs_latin():
    with pytest.raises(Invalid): slug("условные предложения")
