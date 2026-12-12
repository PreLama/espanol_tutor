import dataclasses, json, pytest
from datetime import datetime, timedelta, timezone
from tutorlib import estado, novedades, store
from fakes import sembrar

VER = "abc123def456"
SHA_VIEJO, SHA_NUEVO = VER + "0" * 28, "f" * 40
def src(s): return json.dumps({"hook_event_name": "SessionStart", "source": s})
@pytest.fixture
def instalado(ctx, tmp_path, tdir):   # плагин в кеше Claude, папка с marketplace от установщика
    p = tmp_path / "plugins/cache/espanol/espanol" / VER
    (p / "rules").mkdir(parents=True)
    (p / "rules/tutor.md").write_text("ПРАВИЛА")
    (p / "NOVEDADES.md").write_text("# Что нового\n\nтекст\n\n## 2026-12-12\n- Новое «одно».\n- Второе\n\n## 2026-12-01\n- Старое\n")
    ctx.plugin = p
    (tdir / ".claude").mkdir()
    (tdir / ".claude/settings.local.json").write_text(json.dumps({"extraKnownMarketplaces": {"espanol": {
        "source": {"source": "github", "repo": "yo/fork", "ref": "main"}, "autoUpdate": False}}}))
    return ctx
def cache(tdir): return json.loads((tdir / ".tutor" / novedades.ARCHIVO).read_text())

def test_aviso_de_version_nueva_y_cache(instalado, tdir):
    pedidos = []
    def bajar(repo, ref, t): pedidos.append((repo, ref)); return SHA_NUEVO
    assert novedades.linea(instalado, bajar) == novedades.HAY and pedidos == [("yo/fork", "main")]
    assert novedades.linea(instalado, bajar) == novedades.HAY and len(pedidos) == 1     # сутки не спрашивает GitHub
    instalado.clock = lambda: datetime(2026, 12, 12, 11, tzinfo=timezone.utc)
    assert novedades.linea(instalado, lambda *a: SHA_VIEJO) is None and cache(tdir)["sha"] == SHA_VIEJO
def test_sin_red_no_avisa_y_no_reintenta(instalado, tdir):
    pedidos = []
    assert novedades.linea(instalado, lambda *a: pedidos.append(1)) is None
    assert novedades.linea(instalado, lambda *a: pedidos.append(1)) is None and pedidos == [1]
def test_tras_actualizar_dice_que_hay_de_nuevo(instalado, tdir):
    (tdir / ".tutor" / novedades.ARCHIVO).write_text(json.dumps({"visto": "000000000000", "sha": SHA_VIEJO,
                                                                  "t": "2026-12-11T09:00:00Z"}))
    assert novedades.linea(instalado, lambda *a: SHA_VIEJO) == "Репетитор обновлен: Новое одно; Второе"
    assert novedades.linea(instalado) is None and cache(tdir)["visto"] == VER
def test_dev_y_fuente_rara_sin_red(ctx, instalado, tdir):
    ctx.plugin = tdir   # не кеш плагинов: версии нет, ни сети, ни записи
    assert novedades.linea(ctx, lambda *a: pytest.fail("сеть")) is None and not (tdir / ".tutor" / novedades.ARCHIVO).exists()
    ctx.plugin = instalado.plugin
    (tdir / ".claude/settings.local.json").write_text(json.dumps({"extraKnownMarketplaces": {"espanol": {
        "source": {"repo": "a/b/../../x?y", "ref": "main"}}}}))
    assert novedades.linea(ctx, lambda *a: pytest.fail("сеть")) is None
def test_hook_lleva_el_aviso(instalado, monkeypatch):
    monkeypatch.setattr(estado, "checks", lambda ctx: [])
    monkeypatch.setattr(novedades, "bajar_sha", lambda *a: SHA_NUEVO)
    sembrar(instalado, onboarding="listo")
    h = json.loads(estado.hook(instalado, src("startup")))["hookSpecificOutput"]["additionalContext"]
    assert "скажи дословно: «" + novedades.HAY + ".»" in h
    h = json.loads(estado.hook(instalado, src("compact")))["hookSpecificOutput"]["additionalContext"]
    assert novedades.HAY not in h
def test_boton_antes_de_la_comprobacion(instalado, tdir):   # кеш знает новый SHA, ученик уже поставил его кнопкой
    (tdir / ".tutor" / novedades.ARCHIVO).write_text(json.dumps({"visto": "000000000000", "sha": SHA_NUEVO,
                                                                  "t": "2026-12-11T09:00:00Z"}))
    assert novedades.linea(instalado, lambda *a: SHA_VIEJO).startswith(novedades.HECHO)
    assert novedades.linea(instalado, lambda *a: pytest.fail("сеть")) is None
def test_fallo_no_borra_sha(instalado, tdir):
    assert novedades.linea(instalado, lambda *a: SHA_NUEVO) == novedades.HAY
    instalado.clock = lambda: datetime(2026, 12, 13, 11, tzinfo=timezone.utc)
    assert novedades.linea(instalado, lambda *a: None) == novedades.HAY and cache(tdir)["t"] == "2026-12-13T11:00:00Z"
def test_version_rara_y_fallo_no_tumban(instalado, tmp_path, monkeypatch):
    rara = tmp_path / "plugins/cache/espanol/espanol/1.0.0"; rara.mkdir(parents=True)
    instalado.plugin = rara
    assert novedades.linea(instalado, lambda *a: pytest.fail("сеть")) is None
    def boom(ctx): raise UnicodeDecodeError("utf-8", b"", 0, 1, "x")
    monkeypatch.setattr(novedades, "linea", boom); monkeypatch.setattr(estado, "checks", lambda ctx: [])
    instalado.plugin = tmp_path / "plugins/cache/espanol/espanol" / VER
    sembrar(instalado, onboarding="listo")
    assert "hookSpecificOutput" in json.loads(estado.hook(instalado, src("startup")))
