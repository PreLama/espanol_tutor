from tutorlib import curriculum


def test_estado_da_objetivos(run):
    assert run("perfil", "set", "objetivos=vida,dele", "trabajo=medicina")[0] == 0
    out = run("estado")[1].lower()
    assert "dele" in out and "medicina" in out


def test_buscar_da_ru_trampas(run, ctx):
    t = next(t for t in curriculum.load(ctx.curriculum_path).values() if t.ru_trampas)
    assert t.ru_trampas in run("tema", "buscar", t.es)[1]
