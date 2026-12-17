import dataclasses, importlib.util, json, pytest, time, urllib.request
from datetime import datetime, timezone
from tutorlib import estado, novedades
from conftest import src
from fakes import sembrar

VER = "abc123def456"
SHA_VIEJO, SHA_NUEVO = VER + "0" * 28, "f" * 40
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
def test_tras_saltar_versiones_dice_todas(instalado, tdir):   # пропущенные выпуски: все записи новее виденной, а не одна верхняя
    (instalado.plugin / "NOVEDADES.md").write_text("# Что нового\n\n## C\n- Третье\n\n## B\n- Второе\n\n## A\n- Первое\n")
    (tdir / ".tutor" / novedades.ARCHIVO).write_text(json.dumps({"visto": "000000000000", "nota": "A"}))
    assert novedades.linea(instalado, lambda *a: None) == "Репетитор обновлен: Третье; Второе" and cache(tdir)["nota"] == "C"
def test_dev_y_fuente_rara_sin_red(ctx, instalado, tdir):
    ctx.plugin = tdir   # не кеш плагинов: версии нет, ни сети, ни записи
    assert novedades.linea(ctx, lambda *a: pytest.fail("сеть")) is None and not (tdir / ".tutor" / novedades.ARCHIVO).exists()
    ctx.plugin = instalado.plugin
    (tdir / ".claude/settings.local.json").write_text(json.dumps({"extraKnownMarketplaces": {"espanol": {
        "source": {"repo": "a/b/../../x?y", "ref": "main"}}}}))
    assert novedades.linea(ctx, lambda *a: pytest.fail("сеть")) is None
    for repo, ref in (("a/b..c", "main"), ("yo/fork", "../x"), ("я/fork", "main"), ("yo/fork", "ветка")):   # «..» и не-ASCII
        (tdir / ".claude/settings.local.json").write_text(json.dumps({"extraKnownMarketplaces": {"espanol": {
            "source": {"repo": repo, "ref": ref}}}}), encoding="utf-8")
        assert novedades._fuente(ctx) is None
def test_hook_lleva_el_aviso(instalado, monkeypatch):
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
    monkeypatch.setattr(novedades, "linea", boom)
    instalado.plugin = tmp_path / "plugins/cache/espanol/espanol" / VER
    sembrar(instalado, onboarding="listo")
    assert "hookSpecificOutput" in json.loads(estado.hook(instalado, src("startup")))

def test_fecha_del_futuro_es_vieja(instalado, tdir):   # сбой часов не должен останавливать проверки
    (tdir / ".tutor" / novedades.ARCHIVO).write_text(json.dumps({"visto": VER, "sha": SHA_VIEJO, "t": "2030-01-01T00:00:00Z"}))
    pedidos = []
    def bajar(repo, ref, t): pedidos.append(1); return SHA_NUEVO
    assert novedades.linea(instalado, bajar) == novedades.HAY and pedidos == [1]
    assert cache(tdir)["t"] == "2026-12-11T10:00:00Z"
def test_nota_por_cfg(instalado):
    instalado.cfg = dataclasses.replace(instalado.cfg, NOTA_MAX=5)
    assert novedades.nota_local(instalado) == "Новое"
    instalado.cfg = dataclasses.replace(instalado.cfg, NOTA_MAX=16)   # не влез второй пункт - он не режется посредине
    assert novedades.nota_local(instalado) == "Новое одно"
@pytest.mark.parametrize("texto", [None, "# Что нового\n\nбез записей\n", "# Что нового\n\n## 2026-12-12\n\n"])
def test_nota_sin_novedades(instalado, texto):   # нет файла, нет записи, пустая запись: без заметки и без падения
    f = instalado.plugin / "NOVEDADES.md"
    f.unlink() if texto is None else f.write_text(texto)
    assert novedades.nota_local(instalado) is None
def test_en_cache(ctx, tmp_path):
    ctx.plugin = tmp_path / "plugins/cache/espanol/espanol/1.0.0"
    assert novedades.en_cache(ctx) and novedades._version(ctx) is None   # в кеше, но не каталог SHA
    ctx.plugin = tmp_path / "dev"
    assert not novedades.en_cache(ctx)

class _Resp:   # ответ urlopen: контекстный менеджер с read(n)
    def __init__(self, data): self.data = data
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n): return self.data[:n]
@pytest.fixture
def bajar_real(monkeypatch):   # conftest глушит novedades.bajar_sha; настоящая функция - из свежей копии модуля
    spec = importlib.util.spec_from_file_location("novedades_real", novedades.__file__)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.bajar_sha
def test_bajar_sha_vale(bajar_real, monkeypatch):
    vistos = []
    def urlopen(req, timeout): vistos.append((req.full_url, req.get_header("Accept"), timeout)); return _Resp((SHA_NUEVO + "\n").encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert bajar_real("yo/fork", "main", 1.5) == SHA_NUEVO
    assert vistos == [("https://api.github.com/repos/yo/fork/commits/main", "application/vnd.github.sha", 1.5)]
@pytest.mark.parametrize("cuerpo", [b"<html>captcha</html>", b"", b"F" * 40, (SHA_NUEVO + "ab").encode(), "я".encode() * 30])
def test_bajar_sha_basura(bajar_real, monkeypatch, cuerpo):   # не 40 строчных hex: None; лишнее после 100 байт не читается
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: _Resp(cuerpo))
    assert bajar_real("yo/fork", "main", 1.5) is None
def test_bajar_sha_lenta(bajar_real, monkeypatch):   # DNS не подчиняется timeout urllib: поток с join возвращает None вовремя
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: time.sleep(1) or _Resp(SHA_NUEVO.encode()))
    t0 = time.monotonic()
    assert bajar_real("yo/fork", "main", 0.1) is None and time.monotonic() - t0 < 0.8
@pytest.mark.parametrize("exc", [OSError("нет сети"), TimeoutError(), ValueError("x")])
def test_bajar_sha_excepcion(bajar_real, monkeypatch, exc):
    def urlopen(req, timeout): raise exc
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert bajar_real("yo/fork", "main", 1.5) is None
    assert bajar_real("yo/fork", "main", 1.5) is None
def test_hook_tras_actualizar_no_pierde_el_estado(instalado, tdir):   # длинная заметка не вытесняет состояние ученика
    sembrar(instalado, [f"la cosa{i}" for i in range(5)], onboarding="listo", nombre="Ana")
    (instalado.plugin / "NOVEDADES.md").write_text("# Что нового\n\n## 2026-12-12\n" + "".join(f"- Пункт {i} " + "я" * 60 + "\n" for i in range(30)))
    (tdir / ".tutor" / novedades.ARCHIVO).write_text(json.dumps({"visto": "000000000000", "nota": "нет"}))
    completo = estado.compacto(instalado, estado.store.load(instalado))
    instalado.cfg = dataclasses.replace(instalado.cfg, CONTEXT_MAX=len("ПРАВИЛА") + 2 + len(completo) + 400, APERTURA_CANAL="contexto")
    o = json.loads(estado.hook(instalado, src("startup")))["hookSpecificOutput"]["additionalContext"]
    assert completo in o and novedades.HECHO + "." in o and len(o) < instalado.cfg.CONTEXT_MAX
