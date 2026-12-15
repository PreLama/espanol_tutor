import dataclasses, json, pytest, subprocess, sys
import instalar_settings as ins
from tutorlib import bloque
from conftest import REPO

# форма сверена в шаге 1 (CLI 2.1.329, 2026-12-12): plugin list --json - список записей с id, scope, enabled,
# projectPath (у local), version, installPath; scope бывают user, local, synced (плагины claude.ai - отдельный
# scope synced, не user). ref - внутри source: marketplace add 'repo#ref' --scope local в 9.3 (e) записал его
# в extraKnownMarketplaces без autoUpdate; autoUpdate - рядом с source, установщик пишет false (дизайн 7).
ESPANOL = {"source": {"source": "github", "repo": "PreLama/espanol_tutor", "ref": "stable"}, "autoUpdate": False}
MARCA = "<!-- espanol:begin sha256="
REPO_ARGS = ["--repo", "PreLama/espanol_tutor", "--ref", "stable"]
def run(*a): return ins.main([*REPO_ARGS, *a])   # --repo и --ref обязательны
def p(c, n="settings.local.json"): return c / ".claude" / n
def leer(c): return json.loads(p(c).read_text())
def poner(c, texto): p(c).parent.mkdir(parents=True, exist_ok=True); p(c).write_text(texto)
def fila(i, scope, **kw): return {"id": i, "scope": scope, "enabled": True, "version": "1", "installPath": "/p", **kw}
LISTA = [fila("espanol@espanol", "user"), fila("superpowers@claude-plugins-official", "user"),
         fila("fmt@team", "project", projectPath="/otro"), fila("notas@synced", "synced"),
         fila("mio@skills-dir", "user"), fila("guard@corp", "managed"), fila("prueba@inline", "session")]
def aislar(c, lista):
    f = c / "l.json"; f.write_text(json.dumps(lista)); return run("--aislar", str(f), str(c))

def test_sin_archivo_y_vacio(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"; a.mkdir(); b.mkdir(); poner(b, "")
    assert run(str(a)) == 0 and run(str(b)) == 0
    for c in (a, b):
        s = leer(c)
        assert s["extraKnownMarketplaces"] == {"espanol": ESPANOL} and s["enabledPlugins"] == {"espanol@espanol": True}
        assert s["permissions"] == {"allow": ["Bash(tutor *)"], "deny": ["Edit(.tutor/**)"]} and "acceptEdits" not in p(c).read_text()
        assert MARCA in (c / "CLAUDE.md").read_text()
    assert not p(a, "settings.local.json.bak").exists() and p(b, "settings.local.json.bak").read_text() == ""
def test_reglas_ajenas_y_bak(tmp_path):
    viejo = {"permissions": {"allow": ["Bash(git status)"], "deny": ["Bash(rm *)"]}, "enabledPlugins": {"foo@bar": True},
             "extraKnownMarketplaces": {"otro": {"source": {"source": "github", "repo": "a/b"}},
                                        "espanol": {"source": {"source": "github", "repo": "x/y"}, "nota": 1}},
             "model": "opus", "x_desconocido": 1}
    poner(tmp_path, json.dumps(viejo))
    assert ins.main(["--repo", "yo/fork", "--ref", "main", str(tmp_path)]) == 0
    s = leer(tmp_path)
    assert s["permissions"] == {"allow": ["Bash(git status)", "Bash(tutor *)"], "deny": ["Bash(rm *)", "Edit(.tutor/**)"]}
    assert s["enabledPlugins"] == {"foo@bar": True, "espanol@espanol": True}           # без --aislar чужие целы
    assert s["extraKnownMarketplaces"]["otro"] == viejo["extraKnownMarketplaces"]["otro"]
    assert s["extraKnownMarketplaces"]["espanol"] == {"source": {"source": "github", "repo": "yo/fork", "ref": "main"},
                                                      "nota": 1, "autoUpdate": False}
    assert s["model"] == "opus" and s["x_desconocido"] == 1 and "syncClaudeAiPlugins" not in s
    assert json.loads(p(tmp_path, "settings.local.json.bak").read_text()) == viejo
def test_repeticion_sin_cambios(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("Mis notas\n")
    run(str(tmp_path))
    def estado():
        return [(f.read_bytes(), f.stat().st_mtime_ns) for f in (p(tmp_path), tmp_path / "CLAUDE.md")]
    antes = estado()
    assert run(str(tmp_path)) == 0 and estado() == antes
    t = (tmp_path / "CLAUDE.md").read_text()
    assert "Mis notas\n" in t and t.count(MARCA) == 1 and t.count("<!-- espanol:end -->") == 1
    assert not p(tmp_path, "settings.local.json.bak").exists()
def test_formato_ajeno_sin_bak(tmp_path):                                        # равенство словарей, не текстов
    poner(tmp_path, json.dumps({"extraKnownMarketplaces": {"espanol": ESPANOL}, "enabledPlugins": {"espanol@espanol": True},
                                "permissions": {"allow": ["Bash(tutor *)"], "deny": ["Edit(.tutor/**)"]}, "promptSuggestionEnabled": False}))
    antes = p(tmp_path).read_bytes()
    assert run(str(tmp_path)) == 0 and p(tmp_path).read_bytes() == antes and not p(tmp_path, "settings.local.json.bak").exists()
def test_json_roto_no_se_toca(tmp_path, capsys):
    poner(tmp_path, "{roto")
    assert run(str(tmp_path)) == 1 and len(capsys.readouterr().out.strip().splitlines()) == 1
    assert p(tmp_path).read_text() == "{roto" and not p(tmp_path, "settings.local.json.bak").exists()
    assert not (tmp_path / "CLAUDE.md").exists()                                  # M6: при отказе папка не меняется
@pytest.mark.parametrize("nota", ["{bad", "{}", "[]"])
def test_nota_de_aislamiento_rota_una_linea(tmp_path, capsys, nota):
    poner(tmp_path, "{}")
    p(tmp_path, "espanol-aislado.json").write_text(nota)
    assert run(str(tmp_path)) == 1 and "espanol-aislado.json поврежден" in capsys.readouterr().out
@pytest.mark.parametrize("ajeno", [[], {"extraKnownMarketplaces": []}, {"extraKnownMarketplaces": {"espanol": 1}},
                                   {"enabledPlugins": []}, {"permissions": []}, {"permissions": {"allow": "x"}},
                                   {"permissions": {"deny": {}}}])
def test_forma_ajena_no_se_toca(tmp_path, capsys, ajeno):   # чужие настройки другой формы: отказ одной строкой, файл цел
    poner(tmp_path, json.dumps(ajeno))
    antes = p(tmp_path).read_bytes()
    assert run(str(tmp_path)) == 1 and len(capsys.readouterr().out.strip().splitlines()) == 1
    assert p(tmp_path).read_bytes() == antes and not p(tmp_path, "settings.local.json.bak").exists()
def test_plugins_no_lista():
    with pytest.raises(ValueError): ins.merge({}, "a/b", "stable", {"id": "x"})
def test_claude_md_roto_una_linea(tmp_path, capsys):                             # M6: не traceback
    (tmp_path / "CLAUDE.md").write_bytes("привет".encode("cp1251"))
    assert run(str(tmp_path)) == 1 and "CLAUDE.md поврежден" in capsys.readouterr().out and not p(tmp_path).exists()
def test_enlaces_se_conservan(tmp_path):                                         # M7: запись идет в цель ссылки
    real = tmp_path / "real"; real.mkdir(); c = tmp_path / "c"; (c / ".claude").mkdir(parents=True)
    (real / "s.json").write_text("{}"); (real / "C.md").write_text("mio\n")
    (c / ".claude/settings.local.json").symlink_to(real / "s.json"); (c / "CLAUDE.md").symlink_to(real / "C.md")
    assert run(str(c)) == 0 and (c / "CLAUDE.md").is_symlink() and (c / ".claude/settings.local.json").is_symlink()
    assert MARCA in (real / "C.md").read_text() and "espanol@espanol" in (real / "s.json").read_text()
def test_aislar(tmp_path):
    assert aislar(tmp_path, LISTA) == 0
    s = leer(tmp_path)
    assert s["enabledPlugins"] == {"espanol@espanol": True, "superpowers@claude-plugins-official": False,
                                   "fmt@team": False, "notas@synced": False, "mio@skills-dir": False}
    assert s["syncClaudeAiPlugins"] is False
    aislar(tmp_path, LISTA + [fila("nuevo@x", "user")])                         # повтор дописывает новые
    assert leer(tmp_path)["enabledPlugins"]["nuevo@x"] is False
def test_comprobar(tmp_path):
    f = tmp_path / "l.json"
    f.write_text(json.dumps(LISTA + [fila("espanol@espanol", "local", projectPath=f"{tmp_path}/x/..")]))
    assert ins.main(["--comprobar", str(f), str(tmp_path)]) == 0
    f.write_text(json.dumps(LISTA))                                               # espanol только со scope user
    assert ins.main(["--comprobar", str(f), str(tmp_path)]) == 1
    assert [x.name for x in tmp_path.iterdir()] == ["l.json"]
def test_bloque_igual_que_tutor(tmp_path, ctx):
    a, b = tmp_path / "a", tmp_path / "b"; a.mkdir(); b.mkdir()
    run(str(a))
    bloque.ensure_for(dataclasses.replace(ctx, root=b, plugin=REPO))
    assert (a / "CLAUDE.md").read_bytes() == (b / "CLAUDE.md").read_bytes()
def test_solo_biblioteca_estandar(tmp_path):                                     # -S: без site-packages, fsrs не найти
    r = subprocess.run([sys.executable, "-S", str(REPO / "scripts/instalar_settings.py"), *REPO_ARGS, str(tmp_path)])
    assert r.returncode == 0 and leer(tmp_path)["enabledPlugins"] == {"espanol@espanol": True}
def test_aislar_se_revierte_sin_bandera(tmp_path):                               # M7
    poner(tmp_path, json.dumps({"enabledPlugins": {"mio@x": False}, "model": "opus"}))
    antes = p(tmp_path).read_text()
    assert aislar(tmp_path, LISTA) == 0 and leer(tmp_path)["syncClaudeAiPlugins"] is False
    assert aislar(tmp_path, LISTA) == 0                                          # повтор с флагом ничего не теряет
    assert run(str(tmp_path)) == 0
    s = leer(tmp_path)
    assert s["enabledPlugins"] == {"mio@x": False, "espanol@espanol": True} and "syncClaudeAiPlugins" not in s
    assert not p(tmp_path, "espanol-aislado.json").exists() and p(tmp_path, "settings.local.json.bak").read_text() == antes

def test_repo_y_ref_obligatorios(tmp_path):
    with pytest.raises(SystemExit) as e:
        ins.main([str(tmp_path)])
    assert e.value.code == 2 and not p(tmp_path).exists()
def test_lista_con_tipos_ajenos(tmp_path):                                       # id/projectPath no строки: ValueError, а не traceback
    for fila_mala in (fila(5, "user"), fila("a@b", "user", projectPath=7)):
        f = tmp_path / "l.json"; f.write_text(json.dumps([fila_mala]))
        assert ins.main(["--comprobar", str(f), str(tmp_path)]) == 2 and aislar(tmp_path, [fila_mala]) == 1
def test_oserror_una_linea_y_nota_antes(tmp_path, capsys, monkeypatch):          # запись настроек упала: traceback нет, заметка уже есть
    def mal(path, text):
        if path.name == "settings.local.json":
            raise OSError("disco")
        return real(path, text)
    real = ins.store.write_atomic
    monkeypatch.setattr(ins.store, "write_atomic", mal)
    assert aislar(tmp_path, LISTA) == 1 and "не удалось" in capsys.readouterr().out
    assert json.loads(p(tmp_path, "espanol-aislado.json").read_text())["sync"] is True


def test_sugerencias_apagadas_sin_pisar_eleccion():   # подсказка в поле ввода выдает ответ задания
    assert ins.merge({}, "a/b", "stable", None)["promptSuggestionEnabled"] is False
    assert ins.merge({"promptSuggestionEnabled": True}, "a/b", "stable", None)["promptSuggestionEnabled"] is True


def test_windows_apaga_powershell(tmp_path, monkeypatch):   # tutor - команда Git Bash; выбор ученика не трогается
    monkeypatch.setattr(ins.sys, "platform", "win32")
    s = ins.merge({}, "a/b", "stable", None); assert s["env"] == {"CLAUDE_CODE_USE_POWERSHELL_TOOL": "0"}
    assert ins.merge({"env": {"CLAUDE_CODE_USE_POWERSHELL_TOOL": "1"}}, "a/b", "stable", None)["env"]["CLAUDE_CODE_USE_POWERSHELL_TOOL"] == "1"
