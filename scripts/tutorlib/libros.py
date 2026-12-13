"""Книги ученика: поиск по libros/catalogo.json и постраничным текстам. Только чтение, без store.

Каталог - данные ученика: книга выбирается только из каталога, путь к тексту не выходит из libros/.
Формат каталога - README, раздел «Библиотека».
"""
import json
import re
from pathlib import Path

from tutorlib import cli, curriculum, textin
from tutorlib.codigos import BAD_CALL, TutorError

CARPETA = "libros"
CATALOGO = "catalogo.json"
LIMITE = 10        # строк выдачи buscar и unidad
PAGINA_MAX = 3000  # символов страницы
CAMPO_MAX = 120    # символов поля каталога в строке выдачи
AYUDA = ("книга - номер или слова названия. Юниты: tutor libro unidad <книга> [<юнит>]; по теме: tutor libro tema <id>; "
         "по словам: tutor libro buscar <слова>; страница: tutor libro pagina <книга> <страница> - проверь ее перед ссылкой. "
         "Ученику - ссылка (книга, юнит, страница) и пересказ, не переписывай")
NO_HAY = "библиотеки нет: в папке занятий нет libros/catalogo.json"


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
                hits.append(f"{_nombre(i, lib)} | PDF стр. {k + 1} | {_corto(frase, 100)}")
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
    print(f"{_nombre(i, libros[i])}, PDF стр. {args.n} из {len(pags)}, текст OCR с ошибками:\n{txt or '(пустая страница)'}", file=ctx.out)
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


cli.register("libro", _setup)
