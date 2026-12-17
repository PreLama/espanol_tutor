"""Книги ученика: libros/catalogo.json, постраничные тексты и учебник школы в профиле.

Каталог - данные ученика: книга выбирается только из каталога, путь к тексту не выходит из libros/.
На Mac файлы читаются средствами системы без зависимостей: PDF - PDFKit через osascript, DOCX, DOC, RTF, ODT,
HTML и TXT - textutil. На остальных системах PDF - pypdfium2 (ставится там вместе с fsrs), DOCX, ODT, HTML и TXT -
стандартная библиотека, RTF и DOC не читаются. EPUB везде - zipfile. «Страница» не-PDF - раздел EPUB или кусок текста.
Формат каталога - docs/propietario.md, раздел «Библиотека».
"""
import json
import posixpath
import re
import subprocess
import sys
import unicodedata
import zipfile
from urllib.parse import unquote
from html.parser import HTMLParser
from xml.etree import ElementTree
from pathlib import Path

from tutorlib import cli, curriculum, render, store, temas, textin
from tutorlib.codigos import BAD_CALL, INTERNAL, TutorError

CARPETA = "libros"
CATALOGO = "catalogo.json"
LIMITE = 10        # строк выдачи buscar и unidad
PAGINA_MAX = 3000  # символов страницы
CAMPO_MAX = 120    # символов поля каталога в строке выдачи
AYUDA = ("книга - номер или слова названия. Юниты: tutor libro unidad <книга> [<юнит>]; по теме: tutor libro tema <id>; "
         "по словам: tutor libro buscar <слова>; страница: tutor libro pagina <книга> <страница> - проверь ее перед ссылкой. "
         "Ученику - ссылка (книга, юнит, страница) и пересказ, не переписывай")
NO_HAY = "библиотеки нет: в папке занятий нет libros/catalogo.json; новая книга - tutor libro nuevos"
CONTENIDO_MAX = 400   # символов contenido юнита
UNIDADES_MAX = 60
AGREGAR_MAX = 9000    # весь JSON agregar: команду длиннее 10 000 символов Claude Code не разбирает (дизайн 5.5); юниты - частями
TEXTO_MIN = 20        # символов текстового слоя на страницу в среднем: меньше - скан
IMAGENES = 20         # картинок страниц в .tutor/paginas: старые удаляются
OSA_S = 120
TEXTUTIL = (".docx", ".doc", ".rtf", ".odt", ".html", ".htm", ".txt")
FORMATOS = (".pdf", ".epub", *TEXTUTIL)
TROZO = 2500          # символов в «странице» файла без страниц
CAMPOS = ("ruta", "titulo", "nivel", "tipo", "claves", "offset_paginas", "unidades")
TIPOS = ("curso_alumno", "cuaderno", "gramatica", "lecturas", "examen", "otro")
FORMA_AGREGAR = ("tutor libro agregar --json '{\"ruta\": \"aula3.pdf\", \"titulo\": \"Aula 3\", \"nivel\": \"B1\", "
                 "\"tipo\": \"curso_alumno\", \"offset_paginas\": \"PDF = стр. книги + 2\", "
                 "\"unidades\": [{\"n\": \"1\", \"titulo\": \"...\", \"paginas\": \"10-21\", \"contenido\": \"...\"}]}'")
# info: «страниц символов_текста»; texto: текст страниц через \f в файл; imagen: страница n в PNG
JXA = """ObjC.import("Quartz"); ObjC.import("AppKit");
function run(a) {
  var d = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[1]));
  if (!d || d.isNil()) return "ERR";
  var n = d.pageCount;
  if (a[0] === "imagen") {
    var k = parseInt(a[2], 10);
    if (!(k >= 1 && k <= n)) return "PAGES " + n;
    var img = d.pageAtIndex(k - 1).thumbnailOfSizeForBox($.NSMakeSize(1400, 1400), $.kPDFDisplayBoxMediaBox);
    var png = $.NSBitmapImageRep.imageRepWithData(img.TIFFRepresentation).representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $());
    return png.writeToFileAtomically(a[3], true) ? "OK " + n : "ERR";
  }
  var out = [], total = 0;
  for (var i = 0; i < n; i++) { var s = d.pageAtIndex(i).string; s = s.isNil() ? "" : s.js; total += s.trim().length; out.push(s); }
  if (a[0] === "texto" && !$(out.join("\\f")).writeToFileAtomicallyEncodingError(a[2], true, $.NSUTF8StringEncoding, null)) return "ERR";
  return "OK " + n + " " + total;
}"""


def existe(root: Path) -> bool:
    return (root / CARPETA / CATALOGO).is_file()


def _corto(v, n: int = CAMPO_MAX) -> str:
    s = " ".join(str(v or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def _cargar(ctx):
    """(база, книги рабочего набора, покрытие тем) или None. _archivo и прочее с «_» - вне набора."""
    base = ctx.root / CARPETA
    try:
        d = json.loads((base / CATALOGO).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise TutorError(BAD_CALL, "каталог библиотеки не читается: libros/catalogo.json не JSON") from None
    if not isinstance(d, dict) or not isinstance(d.get("libros"), list):
        raise TutorError(BAD_CALL, "каталог библиотеки без списка libros")
    libros = [x for x in d["libros"] if isinstance(x, dict) and isinstance(x.get("ruta"), str)
              and x["ruta"] and not x["ruta"].startswith(("_", "/")) and ".." not in Path(x["ruta"]).parts]
    cob = d.get("cobertura_temas")
    temas = cob.get("temas") if isinstance(cob, dict) else None
    return base, libros, temas if isinstance(temas, list) else []


def _texto(ctx, field: str) -> str:
    try:
        return textin.field(field, "texto", ctx.cfg.FIELD_MAX)
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, e.msg) from None


def _pag(ruta: str) -> str:
    """Подпись «страницы»: у не-PDF страниц нет, есть части по TROZO символов."""
    return "PDF стр." if ruta.lower().endswith(".pdf") else "часть"


def _nombre(i: int, lib: dict) -> str:
    return f"{i + 1}. {_corto(lib.get('titulo') or lib['ruta'], 70)}"


def _libro(libros: list, ref: str) -> int:
    ref = ref.strip()
    if ref.isdigit():
        if 1 <= int(ref) <= len(libros):
            return int(ref) - 1
        raise TutorError(BAD_CALL, f"книги {ref} нет: номера - в tutor libro lista")
    q = curriculum._fold(ref).split()
    hits = [i for i, x in enumerate(libros) if q and all(w in curriculum._fold(f"{x.get('titulo', '')} {x['ruta']}") for w in q)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise TutorError(BAD_CALL, "книга не найдена: номера и названия - в tutor libro lista")
    raise TutorError(BAD_CALL, "подходят несколько книг, укажи номер: " + "; ".join(_nombre(i, libros[i]) for i in hits[:LIMITE]))


def _paginas(base: Path, lib: dict) -> list[str] | None:
    """Страницы текста OCR: части между \\f, часть k - страница PDF k. Путь только внутри libros/."""
    rel = (lib.get("ocr") or {}).get("texto_por_paginas") if isinstance(lib.get("ocr"), dict) else None
    if not isinstance(rel, str) or not rel:
        return None
    p = (base / rel).resolve()
    if not p.is_relative_to(base.resolve()) or not p.is_file():
        return None
    return p.read_text(encoding="utf-8", errors="replace").split("\f")


def _unidades(lib: dict) -> list[dict]:
    u = lib.get("unidades")
    return [x for x in u if isinstance(x, dict)] if isinstance(u, list) else []


def _no_abre(path) -> TutorError:
    return TutorError(BAD_CALL, f"PDF {Path(path).name} не открылся: файл поврежден или защищен паролем")


def _pdfium(modo: str, path: Path, *resto) -> list[int]:
    """То же, что JXA, вне macOS."""
    import pypdfium2   # здесь: на Mac его нет
    try:
        with pypdfium2.PdfDocument(path) as d:
            n = len(d)
            if modo == "imagen":
                k, dest = resto
                if not 1 <= k <= n:
                    raise TutorError(BAD_CALL, f"такой страницы нет: в PDF {n} страниц")
                d[k - 1].render(scale=1400 / max(d[k - 1].get_size())).to_pil().save(dest)
                return [n]
            textos = [p.get_textpage().get_text_bounded().replace("\r\n", "\n") for p in d]
    except pypdfium2.PdfiumError:
        raise _no_abre(path) from None
    if modo == "texto":
        Path(resto[0]).write_text("\f".join(textos), encoding="utf-8", newline="")
    return [n, sum(len(t.strip()) for t in textos)]


def _osa(*args) -> list[int]:
    """Числа ответа JXA после OK; PDF не открылся - строка ученику, а не сбой."""
    if sys.platform != "darwin":
        return _pdfium(*args)
    try:
        r = subprocess.run(["osascript", "-l", "JavaScript", "-e", JXA, *map(str, args)],
                           capture_output=True, text=True, timeout=OSA_S)
    except (OSError, subprocess.TimeoutExpired):
        raise TutorError(INTERNAL, "PDF не прочитан: на этом Mac не запустился osascript") from None
    out = r.stdout.strip().split()
    if out[:1] == ["PAGES"]:
        raise TutorError(BAD_CALL, f"такой страницы нет: в PDF {out[1]} страниц")
    if r.returncode != 0 or out[:1] != ["OK"]:
        raise _no_abre(args[1])
    return [int(x) for x in out[1:]]


def _catalogo(base: Path) -> dict:
    """Весь каталог как есть, для записи: чужие ключи (cobertura_temas, _archivo) сохраняются."""
    try:
        d = json.loads((base / CATALOGO).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"libros": []}
    except (OSError, ValueError):
        raise TutorError(BAD_CALL, "каталог библиотеки не читается: libros/catalogo.json не JSON, покажи это тому, кто ставил репетитора") from None
    if not isinstance(d, dict) or not isinstance(d.get("libros", []), list):
        raise TutorError(BAD_CALL, "каталог библиотеки без списка libros, покажи это тому, кто ставил репетитора")
    d.setdefault("libros", [])
    return d


def _pdfs(base: Path) -> list[str]:
    """Книги (FORMATOS) внутри libros/, кроме папок и файлов с «_», «.» и «~» в начале (архив, тексты, служебное, замок Word)."""
    if not base.is_dir():
        return []
    # NFC: имя из Finder бывает в NFD, а поле JSON нормализует textin; APFS находит файл в обеих формах
    return sorted(unicodedata.normalize("NFC", p.relative_to(base).as_posix()) for p in base.rglob("*") if p.suffix.lower() in FORMATOS and p.is_file()
                  and not any(x.startswith(("_", ".", "~")) for x in p.relative_to(base).parts))


def _pdf(ctx, ref: str) -> tuple[Path, str]:
    """(файл, имя для вывода) по пути от libros/ или по книге каталога."""
    base = ctx.root / CARPETA
    ref = _texto(ctx, ref)
    if ref in _pdfs(base):
        return base / ref, ref
    c = _cargar(ctx)
    if c is None:
        raise TutorError(BAD_CALL, "файл не найден: имена файлов - в tutor libro nuevos")
    i = _libro(c[1], ref)
    return base / c[1][i]["ruta"], _nombre(i, c[1][i])


class _Html(HTMLParser):
    BLOQUES = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "title"}

    def __init__(self):
        super().__init__()
        self.partes, self._fuera = [], 0

    def handle_starttag(self, tag, _a):
        self._fuera += tag in ("script", "style")
        if tag in self.BLOQUES:
            self.partes.append("\n")

    def handle_endtag(self, tag):
        self._fuera -= tag in ("script", "style") and self._fuera > 0

    def handle_data(self, data):
        if not self._fuera:
            self.partes.append(data)


def _trozos(texto: str) -> list[str]:
    """Текст без страниц - куски около TROZO символов по границам строк."""
    out, cur = [], ""
    for ln in texto.replace("\f", "\n").splitlines():
        if cur and len(cur) + len(ln) > TROZO:
            out.append(cur)
            cur = ""
        cur += ln + "\n"
    return [*out, cur] if cur.strip() or not out else out


def _epub(path: Path) -> list[str]:
    """Разделы EPUB по порядку чтения (spine), каждый - куски по TROZO."""
    with zipfile.ZipFile(path) as z:
        if "META-INF/encryption.xml" in z.namelist():
            raise TutorError(BAD_CALL, f"{path.name} защищен DRM: нужна копия без защиты или PDF")
        ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container", "o": "http://www.idpf.org/2007/opf"}
        opf = ElementTree.fromstring(z.read("META-INF/container.xml")).find(".//c:rootfile", ns).get("full-path")
        raiz = ElementTree.fromstring(z.read(opf))
        hrefs = {i.get("id"): i.get("href") for i in raiz.iterfind(".//o:manifest/o:item", ns)}
        dirn = opf.rsplit("/", 1)[0] if "/" in opf else ""
        out = []
        for ref in raiz.iterfind(".//o:spine/o:itemref", ns):
            h = _Html()
            try:   # битый раздел не роняет книгу
                href = posixpath.normpath(posixpath.join(dirn, unquote(hrefs[ref.get("idref")].split("#")[0])))
                h.feed(z.read(href).decode("utf-8", "replace"))
            except (KeyError, TypeError):
                continue
            t = re.sub(r"\n\s*\n+", "\n", "".join(h.partes)).strip()
            if t:
                out += _trozos(t)
        return out


def _sin_textutil(path: Path) -> str:
    """Текст DOCX, ODT, HTML и TXT вне macOS."""
    ext = path.suffix.lower()
    if ext in (".docx", ".odt"):
        with zipfile.ZipFile(path) as z:
            raiz = ElementTree.fromstring(z.read("word/document.xml" if ext == ".docx" else "content.xml"))
        return "\n".join("".join(p.itertext()) for p in raiz.iter() if p.tag.rsplit("}", 1)[-1] in ("p", "h"))
    if ext in (".doc", ".rtf"):
        raise TutorError(BAD_CALL, f"файл {path.name}: DOC и RTF читаются только на Mac, сохрани книгу как PDF или DOCX")
    datos = path.read_bytes()
    try:
        t = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        t = datos.decode("cp1252", "replace")   # старый испанский текст из Windows
    if ext == ".txt":
        return t
    h = _Html()
    h.feed(t)
    return "".join(h.partes)


def _textos(path: Path) -> list[str]:
    """«Страницы» не-PDF. Файл не открылся - строка ученику."""
    try:
        if path.suffix.lower() == ".epub":
            return _epub(path)
        if sys.platform != "darwin":
            return _trozos(_sin_textutil(path))
        r = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(path)], capture_output=True, timeout=OSA_S)
        if r.returncode != 0:
            raise ValueError
        return _trozos(r.stdout.decode("utf-8", "replace"))
    except (OSError, ValueError, KeyError, AttributeError, zipfile.BadZipFile, ElementTree.ParseError, subprocess.TimeoutExpired):
        raise TutorError(BAD_CALL, f"файл {path.name} не открылся: он поврежден или формат не тот; сохрани книгу как PDF") from None


def _info(path: Path) -> tuple[int, bool]:
    """(страниц, есть ли текст)."""
    if path.suffix.lower() == ".pdf":
        n, chars = _osa("info", path)
    else:
        t = _textos(path)
        n, chars = len(t), sum(len(x.strip()) for x in t)
    return n, chars >= TEXTO_MIN * max(n, 1)


def _ctx_libros(ctx):
    c = _cargar(ctx)
    if c is None:
        print(NO_HAY, file=ctx.out)
    return c


def cmd_lista(ctx, _args, _stdin):
    c = _ctx_libros(ctx)
    if c is None:
        return 0
    base, libros, _ = c
    lines = []
    for i, x in enumerate(libros):
        claves = str(x.get("claves") or "").split(" ")[0] or "-"
        texto = "есть" if _paginas(base, x) else "нет"
        lines.append(f"{_nombre(i, x)} | {x.get('nivel', '-')} | {x.get('tipo', '-')} | ключи: {claves} | текст: {texto}")
    if not lines:
        print("в каталоге нет книг", file=ctx.out)
        return 0
    print("\n".join([*lines, AYUDA]), file=ctx.out)
    return 0


def cmd_tema(ctx, args, _stdin):
    c = _ctx_libros(ctx)
    if c is None:
        return 0
    _, libros, temas = c
    texto = _texto(ctx, " ".join(args.texto))
    cur = curriculum.load(ctx.curriculum_path)
    tid = curriculum.resolve(cur, texto) or next(iter(curriculum.buscar(cur, {}, texto, 1)), None)
    if tid is None:
        print("темы нет в справочнике: найди id через tutor tema buscar <текст>", file=ctx.out)
        return 0
    idx = {x["ruta"]: i for i, x in enumerate(libros)}
    fuentes = next((t.get("fuentes") for t in temas if isinstance(t, dict) and t.get("id") == tid), None) or []
    lines = [f"{_nombre(idx[f['ruta']], libros[idx[f['ruta']]])} | {_corto(f.get('unidad'))} | {_corto(f.get('paginas'))}"
             for f in fuentes if isinstance(f, dict) and f.get("ruta") in idx]
    if not lines:
        print(f"{tid}: в каталоге источников нет; поищи словами: tutor libro buscar <слова>", file=ctx.out)
        return 0
    print("\n".join([f"{tid} - {cur[tid].es}:", *lines,
                     "страницы по каталогу, не сверены: перед ссылкой открой tutor libro pagina <книга> <страница>"]), file=ctx.out)
    return 0


def cmd_unidad(ctx, args, _stdin):
    c = _ctx_libros(ctx)
    if c is None:
        return 0
    _, libros, _ = c
    i = _libro(libros, _texto(ctx, args.libro))
    lib, us = libros[i], _unidades(libros[i])
    head = [_nombre(i, lib), f"нумерация: {_corto(lib.get('offset_paginas'))}"]
    if args.n is None:
        lines = [f"{_corto(u.get('n'), 10)} «{_corto(u.get('titulo'), 60)}» стр. {_corto(u.get('paginas'), 30)}" for u in us]
        print("\n".join(head + (lines or ["юнитов в каталоге нет"])), file=ctx.out)
        return 0
    n = _texto(ctx, args.n).casefold()
    u = next((u for u in us if str(u.get("n", "")).strip().casefold() == n), None)
    if u is None:
        raise TutorError(BAD_CALL, f"юнита {args.n} нет; юниты: tutor libro unidad {i + 1}")
    print("\n".join(head + [f"юнит {_corto(u.get('n'), 10)} «{_corto(u.get('titulo'), 60)}», стр. {_corto(u.get('paginas'), 30)}",
                            _corto(u.get("contenido"), 800)]), file=ctx.out)
    return 0


def cmd_buscar(ctx, args, _stdin):
    c = _ctx_libros(ctx)
    if c is None:
        return 0
    base, libros, _ = c
    # короткое слово - целиком («por» не находит «portada»), длинное - и как начало («subjuntiv»)
    q = [re.compile(r"\b" + re.escape(w) + (r"\b" if len(w) <= 3 else "")) for w in curriculum._fold(_texto(ctx, " ".join(args.texto))).split()]
    if not q:
        print("совпадений нет", file=ctx.out)
        return 0
    hits = []
    for i, lib in enumerate(libros):   # сначала оглавления: юнит точнее страницы OCR
        for u in _unidades(lib):
            if all(w.search(curriculum._fold(f"{u.get('titulo', '')} {u.get('contenido', '')}")) for w in q):
                hits.append(f"{_nombre(i, lib)} | юнит {_corto(u.get('n'), 10)} «{_corto(u.get('titulo'), 60)}» | стр. {_corto(u.get('paginas'), 30)}")
    for i, lib in enumerate(libros):
        for k, pag in enumerate(_paginas(base, lib) or []):
            lineas = [(ln, curriculum._fold(ln)) for ln in pag.splitlines()]
            if all(any(w.search(f) for _, f in lineas) for w in q):
                frase = next(ln for ln, f in lineas if q[0].search(f))
                hits.append(f"{_nombre(i, lib)} | {_pag(lib['ruta'])} {k + 1} | {_corto(frase, 100)}")
    if not hits:
        print("совпадений нет", file=ctx.out)
        return 0
    resto = f"\nи еще {len(hits) - LIMITE}: уточни слова или открой тему через tutor libro tema <id>" if len(hits) > LIMITE else ""
    print("\n".join(hits[:LIMITE]) + resto, file=ctx.out)
    return 0


def cmd_pagina(ctx, args, _stdin):
    c = _ctx_libros(ctx)
    if c is None:
        return 0
    base, libros, _ = c
    i = _libro(libros, _texto(ctx, args.libro))
    pags = _paginas(base, libros[i])
    if pags is None:
        print(f"{_nombre(i, libros[i])}: текста по страницам нет; открой файл libros/{libros[i]['ruta']}, страница {args.n}", file=ctx.out)
        return 0
    if not 1 <= args.n <= len(pags):
        raise TutorError(BAD_CALL, f"страницы {args.n} нет: в книге {len(pags)} страниц PDF")
    txt = "\n".join(ln.strip() for ln in pags[args.n - 1].splitlines() if ln.strip())
    txt = txt if len(txt) <= PAGINA_MAX else txt[:PAGINA_MAX] + "…"
    print(f"{_nombre(i, libros[i])}, {_pag(libros[i]['ruta'])} {args.n} из {len(pags)}, текст OCR с ошибками:\n{txt or '(пустая страница)'}", file=ctx.out)
    return 0


def cmd_nuevos(ctx, _args, _stdin):
    base = ctx.root / CARPETA
    base.mkdir(exist_ok=True)
    cat = _catalogo(base)
    rutas = {x.get("ruta") for x in cat["libros"] if isinstance(x, dict)} | _textos_ocr(cat)
    todos = [r for r in _pdfs(base) if r not in _textos_ocr(cat)]
    nuevos = [r for r in todos if r not in rutas]
    if not todos:
        abierta = render.abrir(base)
        print(("Папка libros открыта" if abierta else f"Папка для книг: {base}") +
              ": положи туда учебник (PDF, EPUB, DOCX и другие) и скажи «готово».", file=ctx.out)
        return 0
    if not nuevos:
        print("новых книг нет: все файлы в каталоге, список - tutor libro lista", file=ctx.out)
        return 0
    lines = []
    for r in nuevos[:LIMITE]:
        n, hay = _info(base / r)
        lines.append(f"{r} | {n} стр. | текст: {'есть' if hay else 'нет, скан'}")
    resto = [f"и еще {len(nuevos) - LIMITE}: они появятся после записи этих"] if len(nuevos) > LIMITE else []
    print("\n".join(["новые книги:", *lines, *resto,
                     "оглавление: tutor libro ver <файл> <страница>; запись: " + FORMA_AGREGAR]), file=ctx.out)
    return 0


def cmd_ver(ctx, args, _stdin):
    pdf, nombre = _pdf(ctx, args.libro)
    if pdf.suffix.lower() != ".pdf":
        pags = _textos(pdf)
        if not 1 <= args.n <= len(pags):
            raise TutorError(BAD_CALL, f"такой части нет: в файле {len(pags)} частей")
        txt = "\n".join(ln.strip() for ln in pags[args.n - 1].splitlines() if ln.strip())
        txt = txt if len(txt) <= PAGINA_MAX else txt[:PAGINA_MAX] + "…"
        print(f"{nombre}, часть {args.n} из {len(pags)}:\n{txt or '(пустая страница)'}", file=ctx.out)
        return 0
    d = ctx.tdir / "paginas"
    d.mkdir(exist_ok=True)
    out = d / f"{re.sub(r'[^0-9A-Za-z]+', '_', pdf.stem)[:40]}-{args.n}.png"
    total = _osa("imagen", pdf, args.n, out)[0]
    for old in sorted(d.glob("*.png"), key=lambda p: p.stat().st_mtime)[:-IMAGENES]:
        old.unlink(missing_ok=True)
    print(f"{nombre}, PDF стр. {args.n} из {total}: прочитай картинку {out}", file=ctx.out)
    return 0


def _textos_ocr(cat: dict) -> set:
    """Тексты OCR, на которые ссылается каталог: .txt рядом с книгой - не новая книга."""
    return {x["ocr"].get("texto_por_paginas") for x in cat["libros"] if isinstance(x, dict) and isinstance(x.get("ocr"), dict)}


def _valida(payload, base: Path, cfg) -> tuple[dict, list[str]]:
    pr = []
    if not isinstance(payload, dict):
        return {}, ["- нужен объект {...}"]
    pr += [f"- {k}: неизвестное поле, поля: {', '.join(CAMPOS)}" for k in payload if k not in CAMPOS]
    lib = {}
    for k in ("ruta", "titulo", "nivel", "tipo", "claves", "offset_paginas"):
        if k not in payload:
            if k in ("ruta", "titulo"):
                pr.append(f"- {k}: обязательное поле")
            continue
        try:
            lib[k] = textin.field(payload[k], k, cfg.FIELD_MAX)
        except textin.Invalid as e:
            pr.append(f"- {e.msg}")
    if "ruta" in lib and (lib["ruta"] not in _pdfs(base) or lib["ruta"] in _textos_ocr(_catalogo(base))):
        pr.append("- ruta: такого файла в libros нет, имена - в tutor libro nuevos")
    if lib.get("nivel") and lib["nivel"] not in temas.LEVELS:
        pr.append(f"- nivel: допустимо {', '.join(temas.LEVELS)}")
    if lib.get("tipo") and lib["tipo"] not in TIPOS:
        pr.append(f"- tipo: допустимо {', '.join(TIPOS)}")
    us = payload.get("unidades", [])
    if not isinstance(us, list) or len(us) > UNIDADES_MAX:
        pr.append(f"- unidades: нужен список до {UNIDADES_MAX} юнитов")
        us = []
    lib["unidades"] = []
    for j, u in enumerate(us):
        if not isinstance(u, dict) or set(u) - {"n", "titulo", "paginas", "contenido"} or "n" not in u:
            pr.append(f"- unidades[{j}]: нужен объект с n и полями titulo, paginas, contenido")
            continue
        v = {}
        for k in ("n", "titulo", "paginas", "contenido"):
            if k in u:
                try:
                    v[k] = textin.field(str(u[k]) if isinstance(u[k], int) else u[k], f"unidades[{j}].{k}",
                                        CONTENIDO_MAX if k == "contenido" else cfg.FIELD_MAX)
                except textin.Invalid as e:
                    pr.append(f"- {e.msg}")
        lib["unidades"].append(v)
    if "unidades" not in payload:
        del lib["unidades"]
    return lib, pr


def cmd_agregar(ctx, args, _stdin):
    base = ctx.root / CARPETA
    if len(args.json) > AGREGAR_MAX:
        raise TutorError(BAD_CALL, f"JSON книги длиннее {AGREGAR_MAX} символов: сократи contenido юнитов")
    try:
        payload = json.loads(args.json)
    except ValueError:
        raise TutorError(BAD_CALL, f"JSON книги не разобран; форма: {FORMA_AGREGAR}") from None
    lib, pr = _valida(payload, base, ctx.cfg)
    if pr:
        raise TutorError(BAD_CALL, "книга не записана:\n" + "\n".join(pr[:10]) + f"\nформа: {FORMA_AGREGAR}")
    cat = _catalogo(base)
    viejo = next((x for x in cat["libros"] if isinstance(x, dict) and x.get("ruta") == lib["ruta"]), None)
    if viejo is None:
        viejo = {}
        cat["libros"].append(viejo)
    nuevas = lib.pop("unidades", None)
    viejo.update(lib)
    if nuevas is not None:
        us = [u for u in viejo.get("unidades", []) if isinstance(u, dict)] if isinstance(viejo.get("unidades"), list) else []
        por_n = {str(u.get("n")): u for u in us}
        for u in nuevas:
            if u["n"] in por_n:
                por_n[u["n"]].update(u)
            else:
                us.append(u)
                por_n[u["n"]] = u
        viejo["unidades"] = us
    ocr = viejo.get("ocr") if isinstance(viejo.get("ocr"), dict) else {}
    texto = "есть" if ocr.get("texto_por_paginas") else None
    if texto is None:   # текст - один раз: книга не меняется, а толстый PDF читается секунды
        rel = f"_texto/{lib['ruta']}.txt"
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        if lib["ruta"].lower().endswith(".pdf"):
            n, chars = _osa("texto", base / lib["ruta"], base / rel)
        else:
            t = _textos(base / lib["ruta"])
            store.write_atomic(base / rel, "\f".join(t))
            n, chars = len(t), sum(len(x.strip()) for x in t)
        if chars >= TEXTO_MIN * max(n, 1):
            viejo["ocr"] = {**ocr, "texto_por_paginas": rel}
            texto = "есть"
        else:
            (base / rel).unlink(missing_ok=True)
            texto = ("нет, скан: поиск по словам не сработает, страницы - через tutor libro ver" if lib["ruta"].lower().endswith(".pdf")
                     else "нет: в файле не нашлось текста, попроси ученика сохранить книгу как PDF")
    store.write_atomic(base / CATALOGO, json.dumps(cat, ensure_ascii=False, indent=2) + "\n")
    i = next(k for k, x in enumerate(_cargar(ctx)[1]) if x["ruta"] == lib["ruta"])
    print(f"Книга записана: {_nombre(i, viejo)}, юнитов: {len(_unidades(viejo))}, текст: {texto}.", file=ctx.out)
    return 0


def linea_curso(ctx, perfil: dict) -> str | None:
    """Строка сводки про учебник школы: книга из каталога и юнит. Нет книги и юнита - None."""
    u, ruta = _corto(perfil.get("unidad"), 20), perfil.get("libro")   # строка в зоне обрезки хука: коротко
    c = _cargar_quieto(ctx) if ruta else None
    i = next((k for k, x in enumerate(c[1]) if x["ruta"] == ruta), None) if c else None
    if i is None:
        return f"Юнит учебника: {u}" if u else None
    return f"Учебник: книга {i + 1}. {_corto(c[1][i].get('titulo') or ruta, 40)}" + (f", юнит {u}" if u else "")


def _cargar_quieto(ctx):
    try:
        return _cargar(ctx)
    except TutorError:   # сломанный каталог не роняет сводку: о нем скажет tutor libro
        return None


def cmd_curso(ctx, args, _stdin):
    c = _ctx_libros(ctx)
    if c is None:
        return 0
    i = _libro(c[1], _texto(ctx, args.libro))
    u = _texto(ctx, args.unidad) if args.unidad else None

    def mutate(d):
        d.state["perfil"]["libro"] = c[1][i]["ruta"]
        if u:
            d.state["perfil"]["unidad"] = u
        return linea_curso(ctx, d.state["perfil"])

    linea, marks = store.write_cycle(ctx, mutate)
    print("\n".join([linea + ": записано", *marks]), file=ctx.out)
    return 0


def _setup(sub):
    p = sub.add_parser("libro").add_subparsers(dest="_libro", required=True)
    p.add_parser("lista").set_defaults(_func=cmd_lista)
    t = p.add_parser("tema")
    t.add_argument("texto", nargs="+")
    t.set_defaults(_func=cmd_tema)
    u = p.add_parser("unidad")
    u.add_argument("libro")
    u.add_argument("n", nargs="?")
    u.set_defaults(_func=cmd_unidad)
    b = p.add_parser("buscar")
    b.add_argument("texto", nargs="+")
    b.set_defaults(_func=cmd_buscar)
    g = p.add_parser("pagina")
    g.add_argument("libro")
    g.add_argument("n", type=int)
    g.set_defaults(_func=cmd_pagina)
    p.add_parser("nuevos").set_defaults(_func=cmd_nuevos)
    v = p.add_parser("ver")
    v.add_argument("libro")
    v.add_argument("n", type=int)
    v.set_defaults(_func=cmd_ver)
    a = p.add_parser("agregar")
    a.add_argument("--json", required=True)
    a.set_defaults(_func=cmd_agregar)
    k = p.add_parser("curso")
    k.add_argument("libro")
    k.add_argument("unidad", nargs="?")
    k.set_defaults(_func=cmd_curso)


cli.register("libro", _setup)
