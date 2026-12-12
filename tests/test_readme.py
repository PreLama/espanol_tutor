import re
from pathlib import Path

def test_readme():
    t = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert 'bash -c "$(curl -fsSL https://raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.sh)"' in t
    for s in ("~/.claude/projects", "коллекции Anki", "чужими личными данными", "Обновить репетитора",
              "tutor panel", "git revert", "git ls-files", "--plugin-dir", "./tests/run.sh", ".tutor/backups", "--aislar"):
        assert s in t, s
    assert not set(t) & {chr(0x451), chr(0x401), chr(0x2014), chr(0x2013)}      # типографика дизайна


GUIAS = Path(__file__).resolve().parents[1] / "guias"


def test_guias():   # их кладет установщик в «Памятки», на Anki ссылается знакомство
    t = {p.name: p.read_text(encoding="utf-8") for p in GUIAS.glob("*.html")}
    assert sorted(t) == ["anki.html", "frases.html", "instalar.html"]
    assert "2055492159" in t["anki.html"] and "смени режим словаря на anki" in t["anki.html"]
    assert 'raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.sh)"</pre>' in t["instalar.html"]
    estilo = {re.search(r"<style>.*?</style>", x, re.S).group() for x in t.values()}
    assert len(estilo) == 1                                                     # один вид у всех памяток
    for x in t.values():
        assert not set(x) & {chr(0x451), chr(0x401), chr(0x2014), chr(0x2013)} and "http://" not in x and "<link" not in x
