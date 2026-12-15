import re

import pytest

from conftest import REPO

NOT_ALLOWED = {chr(0x451), chr(0x401), chr(0x2014), chr(0x2013)}      # типографика: без е с точками и длинных тире


TEXTOS = ["README.md", "docs/propietario.md", "NOVEDADES.md", "AGENTS.md", "DISENO.md", "rules/tutor.md", "rules/tutor.json",
          *sorted(str(p.relative_to(REPO)) for g in ("templates/*", "skills/*/SKILL.md", "guias/*.html") for p in REPO.glob(g))]


@pytest.mark.parametrize("rel", TEXTOS)
def test_tipografia(rel):
    assert not set((REPO / rel).read_text(encoding="utf-8")) & NOT_ALLOWED, rel


def test_readme():
    t = (REPO / "README.md").read_text(encoding="utf-8")
    assert 'bash -c "$(curl -fsSL https://raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.sh)"' in t
    assert "irm https://raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.ps1 | iex" in t
    for s in ("~/.claude/projects", "коллекции Anki", "чужими личными данными", "Обновить репетитора", "docs/propietario.md"):
        assert s in t, s
    d = (REPO / "docs/propietario.md").read_text(encoding="utf-8")
    for s in ("tutor panel", "git revert", "git ls-files", "--plugin-dir", "./tests/run.sh", ".tutor/backups", "--aislar"):
        assert s in d, s


GUIAS = REPO / "guias"


def test_guias():   # их кладет установщик в «Памятки», на Anki ссылается знакомство
    t = {p.name: p.read_text(encoding="utf-8") for p in GUIAS.glob("*.html")}
    assert sorted(t) == ["1-instalar.html", "2-frases.html", "3-anki.html"]
    assert "2055492159" in t["3-anki.html"] and "смени режим словаря на anki" in t["3-anki.html"]
    assert 'raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.sh)"</pre>' in t["1-instalar.html"]
    assert 'stable/instalar.ps1 | iex</pre>' in t["1-instalar.html"]
    estilo = {re.search(r"<style>.*?</style>", x, re.S).group() for x in t.values()}
    assert len(estilo) == 1                                                     # один вид у всех памяток
    for x in t.values():
        assert "http://" not in x and "<link" not in x
    copia = {re.search(r"<script>.*?</script>", x, re.S).group() for x in t.values() if "<script>" in x}
    assert len(copia) == 1 and all(x.count('data-copy="') == x.count('aria-live="polite"') for x in t.values())   # скрипт копирования один
