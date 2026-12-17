"""Результаты упражнений и журнал ошибок; resultado, error (дизайн 5.3, 5.4)."""
from collections import Counter
from datetime import date

from tutorlib import cli, curriculum, dias, memoria, perfil, store, temas, textin, vocab
from tutorlib.dias import local_day, parse_iso
from tutorlib.codigos import BAD_CALL, TutorError

SUBTIPOS = ("forma", "uso", "eleccion_tiempo", "concordancia", "regimen", "lexico", "calco", "ortografia")


def add(d: store.Datos, items: list[tuple[str, str | None]], t: str, clase_id: str | None, palabras: list[int] = ()) -> None:
    extra = {"palabras": list(palabras)} if palabras else {}
    d.errores.extend({"t": t, "sub": s, "tema": tm, "clase_id": clase_id, **extra} for s, tm in items)


def _palabras(d, raws: list[str], cfg) -> list[int]:
    """--palabra: id или слово, как оно записано в словаре; неизвестное - отказ до записи."""
    out = []
    for raw in raws:
        try:
            m = ([p for p in d.vocab["palabras"] if p["id"] == int(raw)] if raw.isascii() and raw.isdigit()
                 else vocab.buscar(d.vocab, textin.field(raw, "--palabra", cfg.FIELD_MAX)))
        except textin.Invalid as e:
            raise TutorError(BAD_CALL, e.msg) from None
        if not m:
            raise TutorError(BAD_CALL, f"слова {raw} нет в словаре: в --palabra - id или слово, как оно записано в словаре")
        if len(m) > 1:
            raise TutorError(BAD_CALL, vocab.varias_formas(m, con_id=True) + " или id" if all(p.get("forma") for p in m)
                             else vocab.varias(m) + " или его id")
        out.append(m[0]["id"])
    return list(dict.fromkeys(out))


def _a_palabras(d, ids: list[int], r: str, ctx) -> str:
    """Слова упражнения: ошибка ставит карточку на ближайший повтор, ok - только строка журнала."""
    if store.is_anki(d.state["perfil"]):   # расписание в Anki: связь со словом - только в записи ошибки
        return ""
    por_id = {p["id"]: p for p in d.vocab["palabras"]}
    # новая карточка (и любая в режиме anki) срока не имеет: ее в строку не пишем
    pal = [por_id[i]["es"] for i in ids if memoria.estado(por_id[i], memoria.ejercicio(d, i, r, ctx)["tarjeta"]) is not None]
    return "; на ближайший повтор: " + ", ".join(pal) if r != "ok" and pal else ""


def por_tema(d, desde: date, tz, start_hour: int, cur: dict | None = None) -> dict[str, int]:
    c = Counter()
    for e in d.errores:
        tm = e.get("tema")
        if tm and local_day(parse_iso(e["t"]), tz, start_hour) >= desde:
            c[curriculum.canonical(cur, tm) if cur else tm] += 1
    return dict(c)


def por_subtipo(d, desde: date | None = None, tz=None, start_hour: int = 0) -> dict[str, int]:
    if desde is not None and tz is None:   # без пояса день считался бы по системному
        raise TypeError("por_subtipo: с desde нужен tz")
    return dict(Counter(e["sub"] for e in d.errores
                        if desde is None or local_day(parse_iso(e["t"]), tz, start_hour) >= desde))


def _check_sub(s: str) -> None:
    if s not in SUBTIPOS:
        raise TutorError(BAD_CALL, f"неизвестный подтип {s}, подтипы: {', '.join(SUBTIPOS)}")


def _tema(state, cur, raw: str) -> str:
    tid = temas.resolve_id(state, cur, raw)
    if tid is None:
        raise TutorError(BAD_CALL, f"неизвестная тема {raw}: найди id через tutor tema buscar <текст>")
    return tid


def cmd_resultado(ctx, args, _stdin):
    cur = curriculum.load(ctx.curriculum_path)

    def mutate(d):
        tid = _tema(d.state, cur, args.tema)
        ids = _palabras(d, args.palabra, ctx.cfg)
        for s in args.error + args.extra:
            _check_sub(s)
        if args.placement and tid.startswith("p:"):
            raise TutorError(BAD_CALL, "в лесенке - только темы справочника")
        if args.placement and d.state["perfil"].get("onboarding") == "listo":
            raise TutorError(BAD_CALL, "лесенка только в знакомстве, а оно закончено")
        extra = None
        if args.placement:
            perfil.lesenka_check(d.state, cur, tid)
            if not (args.item and args.clave and args.respuesta):
                raise TutorError(BAD_CALL, "в лесенке нужны --item (задание), --clave (верный ответ) и --respuesta (ответ ученика)")
            try:
                extra = {k: textin.field(v, f"--{n}", perfil.ITEM_MAX if k == "q" else ctx.cfg.FIELD_MAX) for k, n, v in
                         (("q", "item", args.item), ("k", "clave", args.clave), ("a", "respuesta", args.respuesta))}
            except textin.Invalid as e:
                raise TutorError(BAD_CALL, e.msg) from None
            extra["n"] = len(perfil.lesenka_filas(d.state, cur)) + 1
            extra["v"] = perfil.LESENKA_V
        temas.canon(d.state, cur, ctx.cfg, ctx.tz)
        t = dias.now_iso(ctx)
        estado = temas.add_result(d.state, tid, args.r, t, args.placement, ctx.cfg, ctx.tz, extra)
        items = [(s, tid) for s in args.error] + [(s, None) for s in args.extra]
        add(d, items, t, None, ids)
        line = f"записано: {tid} {args.r}, статус {estado}" + (f", ошибок {len(items)}" if items else "") + \
            _a_palabras(d, ids, args.r, ctx)
        return line + ("\n" + perfil.lesenka_texto(perfil.lesenka(d.state, cur)) if args.placement else "")

    line, marks = store.write_cycle(ctx, mutate)
    print("\n".join([line, *marks]), file=ctx.out)
    return 0


def cmd_error(ctx, args, _stdin):
    cur = curriculum.load(ctx.curriculum_path)

    def mutate(d):
        ids = _palabras(d, args.palabra, ctx.cfg)
        items = []
        for raw in args.items:
            s, at, tm = raw.partition("@")
            _check_sub(s)
            if at and not tm:
                raise TutorError(BAD_CALL, "пустая тема после @; форма: tutor error подтип[@тема] ...")
            items.append((s, _tema(d.state, cur, tm) if at else None))
        add(d, items, dias.now_iso(ctx), None, ids)
        return f"записано ошибок: {len(items)}" + _a_palabras(d, ids, "fallo", ctx)

    line, marks = store.write_cycle(ctx, mutate)
    print("\n".join([line, *marks]), file=ctx.out)
    return 0


def _setup_resultado(sub):
    p = sub.add_parser("resultado", usage="tutor resultado <тема> ok|fallo|pista [--error подтип ...] "
                       "[--extra подтип ...] [--palabra id|слово ...] [--placement --item ... --clave ... --respuesta ...] "
                       "(тема и результат - первыми)")
    p.add_argument("tema")
    p.add_argument("r", choices=("ok", "fallo", "pista"))
    p.add_argument("--error", nargs="+", action="extend", default=[])
    p.add_argument("--extra", nargs="+", action="extend", default=[])
    p.add_argument("--palabra", nargs="+", action="extend", default=[])
    p.add_argument("--placement", action="store_true")
    for k in ("--item", "--clave", "--respuesta"):
        p.add_argument(k)
    p.set_defaults(_func=cmd_resultado)


def _setup_error(sub):
    p = sub.add_parser("error")
    p.add_argument("items", nargs="+")
    p.add_argument("--palabra", nargs="+", action="extend", default=[])
    p.set_defaults(_func=cmd_error)


cli.register("resultado", _setup_resultado)
cli.register("error", _setup_error)
