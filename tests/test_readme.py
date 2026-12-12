from pathlib import Path

def test_readme():
    t = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert 'bash -c "$(curl -fsSL https://raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.sh)"' in t
    for s in ("~/.claude/projects", "коллекции Anki", "чужими личными данными", "Обновить репетитора",
              "tutor panel", "git revert", "git ls-files", "--plugin-dir", "./tests/run.sh", ".tutor/backups", "--aislar"):
        assert s in t, s
    assert not set(t) & {chr(0x451), chr(0x401), chr(0x2014), chr(0x2013)}      # типографика дизайна


def test_guia_anki():   # на нее ссылается знакомство: ссылка не должна вести в пустоту
    t = (Path(__file__).resolve().parents[1] / "guias" / "anki.md").read_text(encoding="utf-8")
    assert "2055492159" in t and "смени режим словаря на anki" in t and "ankiweb.net" in t
    assert not set(t) & {chr(0x451), chr(0x401), chr(0x2014), chr(0x2013)}
