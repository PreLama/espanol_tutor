"""Карточки словаря: дубликаты, слияние, удаление (дизайн 5.6)."""
from tutorlib import cli, store, textin
from tutorlib.errors import BAD_CALL, REFUSED, TutorError


def find(vocab: dict, es: str) -> list[dict]:
    key, art = textin.dup_key(es)
    out = []
    for p in vocab["palabras"]:
        k, a = textin.dup_key(p["es"])
        if k == key and (a == art or a is None or art is None):
            out.append(p)
    return out


def varias(cards: list[dict]) -> str:
    return "несколько слов подходят: " + ", ".join(p["es"] for p in cards) + "; укажи слово с артиклем"


def add_or_merge(vocab, item, t, fuente, clase_id) -> dict:
    m = find(vocab, item["es"])
    if len(m) > 1:
        raise textin.Invalid(varias(m))
    if not m:
        p = {"id": vocab["next_id"], "es": item["es"], "ru": list(item["ru"]),
             "ejemplos": [item["ejemplo"]] if item.get("ejemplo") else [], "fuente": fuente,
             "tags": list(dict.fromkeys(item.get("tags") or [])), "t": t, "clase_id": clase_id,
             "fsrs": None, "dir": "es_ru", "primer_repaso": None, "anki_id": None, "anki_borrada": False}
        vocab["palabras"].append(p)
        vocab["next_id"] += 1
        return p
    [p] = m
    have = {textin.search_key(r) for r in p["ru"]}
    for r in item["ru"]:
        if textin.search_key(r) not in have:
            have.add(textin.search_key(r))
            p["ru"].append(r)
    if item.get("ejemplo") and item["ejemplo"] not in p["ejemplos"]:
        p["ejemplos"].append(item["ejemplo"])
    p["tags"] = list(dict.fromkeys(p["tags"] + list(item.get("tags") or [])))
    if p["fsrs"] is None:
        p["clase_id"] = clase_id
    return p


def quitar(vocab, es) -> dict:
    m = find(vocab, es)
    if not m:
        raise TutorError(REFUSED, "такого слова нет в словаре: " + es)
    if len(m) > 1:
        raise TutorError(REFUSED, varias(m))
    vocab["palabras"].remove(m[0])
    return m[0]


def cmd_quitar(ctx, args, _stdin):
    try:
        es = textin.field(" ".join(args.es), "es", ctx.cfg.FIELD_MAX)
        textin.dup_key(es)
    except textin.Invalid as e:
        raise TutorError(BAD_CALL, e.msg) from None
    card, marks = store.write_cycle(ctx, lambda d: quitar(d.vocab, es))
    # точка расширения задачи 16: anki.delete_note(card) вне замка
    print("\n".join([f"удалено: {card['es']}", *marks]), file=ctx.out)
    return 0


def setup_cli(sub):
    g = sub.add_parser("vocab").add_subparsers(dest="vocab_cmd", required=True)
    q = g.add_parser("quitar")
    q.add_argument("es", nargs="+")
    q.set_defaults(_func=cmd_quitar)


cli.register("vocab", setup_cli)
