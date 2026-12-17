import html
import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

import pytest

from conftest import REPO
from tutorlib import clase, cli, curriculum, perfil, store
from tutorlib.errores import SUBTIPOS
from tutorlib.codigos import TutorError

# --- линтер контракта: вызовы tutor в документах плагина (задача 22) ---

CLASE_FORMA = "json"   # 9.3 (d): heredoc спрашивает разрешение, проходит только --json '...'
APOSTROFE = "апостроф внутри --json только как ’"
HEREDOC = re.compile(r"""<<-?\s*('([^']*)'|"([^"]*)"|([A-Za-z_]\w*))""")
RESULTADOS = {"resultado": {"ok", "fallo", "pista"}}


@dataclass
class Call:
    path: str
    line: int
    args_raw: str
    heredoc: str | None
    json_arg: str | None
    marca: str | None = None    # разделитель heredoc как написан: <<'EOF', <<EOF, <<"EOF"
    resto: str | None = None    # текст после закрывающей ' значения --json


def _cortar_sh(s: str) -> str:   # первый <, >, |, &, ; вне одинарных кавычек
    dentro = False
    for i, ch in enumerate(s):
        if ch == "'":
            dentro = not dentro
        elif not dentro and ch in "<>|&;":
            return s[:i]
    return s


def _comillas_abiertas(s: str) -> bool:
    return s.count("'") % 2 == 1


def _llamada(path, n, texto, lineas, i, kind):
    """texto - все после `tutor`; lineas[i:] - строки после строки вызова (тело heredoc или хвост --json)."""
    heredoc = marca = None
    m = HEREDOC.search(texto)
    if m:
        marca, fin = m.group(0), next(g for g in m.groups()[1:] if g is not None)
        texto = texto[:m.start()] + texto[m.end():]
        cuerpo = []
        for l in lineas[i:]:
            if l == fin:
                break
            cuerpo.append(l)
        heredoc = "\n".join(cuerpo)
    elif "--json" in texto:
        j = i
        while _comillas_abiertas(texto.split("--json", 1)[1]) and j < len(lineas):
            texto += "\n" + lineas[j]
            j += 1
    if kind == "sh":
        texto = _cortar_sh(texto)
    args = texto.strip()
    json_arg = resto = None
    if "--json" in args:
        v = args.split("--json", 1)[1].lstrip()
        if v.startswith("'"):
            cierre = v.find("'", 1)
            json_arg, resto = (v[1:cierre], v[cierre + 1:]) if cierre > 0 else (v[1:], "")
    return Call(path, n, args, heredoc, json_arg, marca, resto)


def extract(text: str, kind: str, path: str = "") -> list[Call]:
    lineas = text.split("\n")
    calls, fence = [], False
    for i, l in enumerate(lineas):
        if kind == "md":
            if l.lstrip().startswith(("```", "~~~")):
                fence = not fence
                continue
            if fence:
                s = l.strip().removeprefix("$ ")   # блок с отступом внутри списка и приглашение оболочки
                if s.startswith("tutor "):
                    calls.append(_llamada(path, i + 1, s[len("tutor "):], lineas, i + 1, kind))
            else:
                calls += [_llamada(path, i + 1, m.group(1), [], 0, kind) for m in re.finditer(r"`tutor\s+([^`]+)`", l)]
        else:
            m = re.search(r'bin/tutor"?\s', l)
            if m:
                calls.append(_llamada(path, i + 1, l[m.end():], lineas, i + 1, kind))
            elif l.startswith("tutor "):
                calls.append(_llamada(path, i + 1, l[len("tutor "):], lineas, i + 1, kind))
    return calls


def _hueco(t: str) -> bool:
    return t.startswith("<") and t.endswith(">")


def check(call: Call, parser, cur_real, cur_min, forma: str, cfg) -> list[str]:
    pr = []
    if call.marca is not None and not re.fullmatch(r"<<-?\s*'[^']*'", call.marca):
        pr.append(f"разделитель heredoc только в одинарных кавычках: {call.marca}")
    if "--json" in call.args_raw:
        if call.json_arg is None:
            pr.append("значение --json - один сегмент в одинарных кавычках")
        elif call.resto and call.resto.strip():
            pr.append(APOSTROFE)
    if '"' in re.sub(r"'[^']*'", "", call.args_raw):
        pr.append("двойные кавычки в аргументах не используются")
    try:
        crudos = shlex.split(call.args_raw)
    except ValueError:
        return pr + ["незакрытая кавычка (апостроф внутри '...'?)"]
    toks = [t.strip("[]") for t in crudos]
    toks = [t for t in toks if t and t != "..."]
    cmd = toks[0] if toks else ""
    pos_res = {"resultado": 2}.get(cmd)
    args, alts = [], []
    for k, t in enumerate(toks):
        if _hueco(t):
            prev = toks[k - 1] if k else ""
            args.append(SUBTIPOS[0] if prev in ("--error", "--extra") else "ok" if k == pos_res else "1")
            alts.append([])
        else:
            opciones = t.split("|")
            args.append(opciones[0])
            alts.append(opciones)
    if call.json_arg is not None and "--json" in args:   # значение --json разбирается целиком
        args = args[:args.index("--json") + 1] + [call.json_arg]
        alts = alts[:len(args) - 1] + [[]]
    try:
        parser.parse_args(cli.libre(args))
    except TutorError as e:
        return pr + [e.line]
    if toks[:2] == ["perfil", "set"]:
        try:
            perfil._parse([tuple(t.split("=", 1)) for t in toks[2:] if "=" in t and not _hueco(t.split("=", 1)[1])], cfg)
        except TutorError as e:
            pr.append(e.line)
    if pos_res is not None and pos_res < len(alts):
        pr += [f"исход {o} не из {sorted(RESULTADOS[cmd])}" for o in alts[pos_res] if o not in RESULTADOS[cmd]]
    subs, temas, en_sub = [], [], False
    for k, t in enumerate(toks):   # значения --error и --extra идут до следующего флага
        if t.startswith("--"):
            en_sub = t in ("--error", "--extra")
        elif en_sub:
            subs += alts[k]
    if cmd == "resultado" and len(alts) > 1:
        temas += alts[1]
    if cmd == "luego" and len(alts) > 2:
        temas += alts[2]
    if cmd == "error":
        for o in (o for a in alts[1:] for o in a):
            s, _, tema = o.partition("@")
            subs.append(s)
            if tema:
                temas.append(tema)
    pr += [f"подтип {s} не из {', '.join(SUBTIPOS)}" for s in subs if s not in SUBTIPOS]
    if cur_real is not None:
        pr += [f"нет темы {t} в справочнике" for t in temas
               if not t.startswith("p:") and curriculum.resolve(cur_real, t) is None]
    if cmd == "clase" and (call.heredoc is not None or call.json_arg is not None):
        if (call.heredoc is not None and forma != "heredoc") or (call.json_arg is not None and forma != "json"):
            pr.append(f"образец clase не в форме {forma}")
        raw = call.heredoc if call.heredoc is not None else call.json_arg
        try:
            payload = clase.parse(raw)
        except TutorError as e:
            return pr + [e.line]
        if cur_real is None and (payload.get("temas") or payload.get("luego")):
            return pr
        pr += clase.validate(payload, store.blank(), cur_real or cur_min, cfg)
    return pr


def archivos() -> list[tuple[Path, str]]:
    out = []
    for base in ("skills", "templates"):
        for p in sorted((REPO / base).rglob("*")) if (REPO / base).is_dir() else []:
            out += [(p, "md" if p.suffix == ".md" else "sh")] if p.is_file() and not p.name.startswith(".") else []
    out += [(p, "html") for p in sorted((REPO / "guias").glob("*.html"))]   # теги снимаются, вызов - строка с tutor
    out += [(REPO / r, k) for r, k in (("rules/tutor.md", "md"), ("README.md", "md"), ("docs/propietario.md", "md"), ("NOVEDADES.md", "md"), ("hooks/session_start", "sh"), ("instalar.sh", "sh"))
            if (REPO / r).exists()]
    return out


REAL = REPO / "curriculum/temas.json"
B = "`" * 3
def bloque(*lineas): return "\n".join(["", B, *lineas, B, ""])

@pytest.fixture(scope="module")
def PARSER():
    import tutor   # noqa: F401 - регистрирует подкоманды
    return cli.build_parser()

@pytest.fixture(scope="module")
def CUR_MIN():
    return curriculum.load(REPO / "tests/fixtures/temas_min.json")

@pytest.fixture
def problemas(PARSER, CUR_MIN):
    def f(texto, cfg, forma="heredoc", cur_real=None):
        return [p for c in extract(texto, "md") for p in check(c, PARSER, cur_real, CUR_MIN, forma, cfg)]
    return f

def test_extraccion():
    md = "Вызови `tutor estado --diag`; `tutor` без аргументов не вызов." + bloque("tutor clase <<'EOF'", '{"unidad": 5}', "EOF")
    assert [c.heredoc for c in extract(md, "md")] == [None, '{"unidad": 5}']
    [c] = extract(bloque("""tutor clase --json '{"unidad":""", " 5}'"), "md")
    assert json.loads(c.json_arg) == {"unidad": 5}
    sh = '"$CLAUDE_PLUGIN_ROOT/bin/tutor" estado --hook <"$t/in" >"$t/out" 2>/dev/null &'
    assert [c.args_raw.split() for c in extract(sh, "sh")] == [["estado", "--hook"]]
    assert extract("Пишущие вызовы tutor идут по одному.", "md") == []
@pytest.mark.parametrize("texto", [
    bloque("tutor clase <<EOF", '{"unidad": 5}', "EOF"), bloque('tutor clase <<"EOF"', '{"unidad": 5}', "EOF"),
    '`tutor tema buscar "por para"`', "`tutor estadoo`", "`tutor estado --foo`", "`tutor resultado`",
    "`tutor resultado <тема> bien`", "`tutor resultado <тема> facil`", "`tutor resultado <тема> ok --error mal`",
    "`tutor vocab review 1 ok`", "`tutor vocab due`", "`tutor vocab buscar x --limite`", "`tutor vocab analisis --por x`", "`tutor vocab etiquetar 1`", "`tutor perfil set espanol=poco`",
    bloque("   $ tutor estadoo").replace(B, "~~~"), "`tutor error mal`", "`tutor error forma:indefinido_irregular`", "`tutor tema buscar 'it's'`", bloque("tutor clase <<'EOF'", "{}", "EOF"),
    bloque("""tutor clase --json '{"unidad": 5}'"""),          # не та форма при forma="heredoc"
])
def test_rechaza(texto, cfg, problemas):
    assert problemas(texto, cfg) != []
@pytest.mark.parametrize("texto", [
    "`tutor estado --diag`", "`tutor perfil set espanol=mixto nombre='Ana'`", "`tutor tema buscar 'por para'`", "`tutor vocab buscar 'tag:verbo es:debil' --limite 20`", "`tutor vocab etiquetar 12 +comida -marcha3::u5`", "`tutor vocab analisis --por tag --dias 30`", "`tutor vocab para_ejercicio comida -n 8`", "`tutor vocab nota <id> 'текст'`", "`tutor vocab pausa 12 --quitar`",
    "`tutor resultado <тема> ok|fallo|pista [--error <подтип> ...] [--extra <подтип> ...] [--placement]`",
    "`tutor resultado <тема> fallo --error concordancia`", "`tutor resultado ser_estar ok --error forma`", "`tutor error concordancia`", "`tutor error forma@indefinido_irregular concordancia lexico`",
    bloque("tutor clase <<'EOF'", """{"unidad": 5, "resumen_md": "it's"}""", "EOF"),
])
def test_acepta(texto, cfg, problemas):
    assert problemas(texto, cfg) == []
def test_ids_de_temas(cfg, problemas, CUR_MIN):
    tid = next(iter(CUR_MIN))
    assert problemas(f"`tutor resultado {tid} ok`", cfg, cur_real=CUR_MIN) == []
    for malo in ("`tutor resultado no_existe ok`", "`tutor luego add no_existe`"):
        assert problemas(malo, cfg, cur_real=CUR_MIN) != []
def test_json_apostrofe(cfg, problemas):
    malo = bloque("""tutor clase --json '{"unidad": 5, "resumen_md": "it'"'"'s"}'""")
    bueno = bloque("""tutor clase --json '{"unidad": 5, "resumen_md": "it’s"}'""")
    assert any("’" in p for p in problemas(malo, cfg, forma="json"))
    assert not any("’" in p for p in problemas(bueno, cfg, forma="json"))
def test_html_y_novedades_en_el_alcance(cfg, PARSER):
    rel = {str(p.relative_to(REPO)) for p, _ in archivos()}
    assert {"NOVEDADES.md", *(f"guias/{p.name}" for p in (REPO / "guias").glob("*.html"))} <= rel
    [c] = extract(html.unescape(re.sub(r"<[^>]+>", "", "<pre>tutor estadoo</pre>")), "sh")   # вызов в html виден линтеру
    assert check(c, PARSER, None, {}, CLASE_FORMA, cfg) != []

def test_documentos_del_plugin(cfg, PARSER, CUR_MIN):
    def texto(path, kind):
        raw = path.read_text()
        return html.unescape(re.sub(r"<[^>]+>", "", raw)) if kind == "html" else raw
    calls = [c for path, kind in archivos()
             for c in extract(texto(path, kind), "sh" if kind == "html" else kind, str(path.relative_to(REPO)))]
    assert calls, "в документах не найден ни один вызов tutor"
    cur_real = curriculum.load(REAL)
    assert [f"{c.path}:{c.line}: {p}" for c in calls
            for p in check(c, PARSER, cur_real, CUR_MIN, CLASE_FORMA, cfg)] == []
def test_archivos_del_contrato_existen():
    skills = ["empezar", "clase", "explicar", "practicar", "repasar", "progreso", "ajustes", "reportar"]
    req = ["rules/tutor.md", "templates/claude_md_block.md", "templates/actualizar.command", "hooks/session_start",
           "instalar.sh", "curriculum/temas.json", *(f"skills/{s}/SKILL.md" for s in skills)]
    assert [r for r in req if not (REPO / r).exists()] == []
