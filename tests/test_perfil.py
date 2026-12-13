from tutorlib import perfil, store

T = '2026-12-11T10:00:00Z'
def S(ctx): return store.load(ctx).state

def test_perfil_set_many_fields(ctx, run):
    code, out = run('perfil', 'set', 'nombre=Ana', 'trato=vy', 'objetivos=vida, dele', 'nivel_curso=A2')
    assert (code, out.strip()) == (0, 'профиль записан: nombre, trato, objetivos, nivel_curso')
    p = S(ctx)['perfil']
    assert (p['nombre'], p['trato'], p['objetivos'], p['nivel_curso']) == ('Ana', 'vy', ['vida', 'dele'], 'A2')
    assert (p['nivel'], p['espanol']) == ('A2', 'ru')                   # 5.3 шаг 1: уровень курса
    assert S(ctx)['temas']['saludar'] == {'estado': 'visto', 'bases': ['inferido'], 'res': []}

def test_perfil_set_bad_calls(run, tdir):
    for args, hint in ((['nivel=C1'], 'A1, A2, B1, B2'), (['color=rojo'], 'nombre'),
                       (['nombre'], 'поле=значение'), (['nombre='], 'nombre'),
                       (['onboarding=pendiente'], 'listo'), (['objetivos=vida,golf'], 'viajes'),
                       (['nombre=Ana', 'genero=x'], 'f, m'), (['onboarding=listo'], 'nivel=')):
        code, out = run('perfil', 'set', *args)
        assert code == 10 and hint in out, args
    assert not (tdir / '.tutor' / 'state.json').exists()

def test_onboarding_anketa_placement(ctx, cur):
    d = store.blank()
    assert perfil.onboarding(d.state) == 'pendiente'
    assert perfil.anketa_faltan(d.state) == ['nombre', 'genero', 'escuela', 'nivel_curso', 'estudia', 'objetivos']
    perfil.set_fields(d, cur, [('trato', 'vy'), ('objetivos', 'trabajo')], ctx)
    assert perfil.onboarding(d.state) == 'parcial'
    assert perfil.anketa_faltan(d.state) == ['nombre', 'genero', 'escuela', 'nivel_curso', 'estudia', 'trabajo']
    d2 = store.blank()
    d2.state['temas']['presente'] = {'estado': 'visto', 'bases': ['probado'], 'res': [{'t': T, 'r': 'ok', 'pl': True}]}
    assert perfil.onboarding(d2.state) == 'parcial'
    assert perfil.placement(d2.state, cur) == [('presente', 'A1', True)]
    d3 = store.blank()
    d3.state['perfil'].update(unidad='5', vocab_modo='anki', espanol='es')
    assert perfil.onboarding(d3.state) == 'pendiente'                    # не поля анкеты

def test_inferido_before_listo(ctx, cur):
    d = store.blank(); s = d.state
    s['temas']['presente'] = {'estado': 'visto', 'bases': ['clase'], 'res': []}
    s['temas']['ser_estar'] = {'estado': 'nuevo', 'bases': [], 'res': [{'t': T, 'r': 'fallo', 'pl': False}]}
    perfil.set_fields(d, cur, [('nivel', 'A2')], ctx)
    assert s['temas']['saludar'] == {'estado': 'visto', 'bases': ['inferido'], 'res': []}
    assert s['temas']['presente']['bases'] == ['clase'] and s['temas']['ser_estar']['estado'] == 'nuevo'
    assert 'indefinido' not in s['temas'] and s['perfil']['espanol'] == 'ru'
    perfil.set_fields(d, cur, [('nivel', 'A1')], ctx)                   # тема на уровне: inferido снят
    assert s['temas']['saludar'] == {'estado': 'nuevo', 'bases': [], 'res': []}
    assert s['temas']['presente']['bases'] == ['clase']

def test_listo_applies_rule_then_freezes(ctx, cur):
    d = store.blank(); s = d.state
    perfil.set_fields(d, cur, [('nivel_curso', 'A2')], ctx)
    perfil.set_fields(d, cur, [('nivel', 'B1'), ('onboarding', 'listo')], ctx)
    assert s['temas']['indefinido']['bases'] == ['inferido'] and s['perfil']['espanol'] == 'mixto'
    assert perfil.onboarding(s) == 'listo'
    perfil.set_fields(d, cur, [('nivel', 'B2')], ctx)
    perfil.set_fields(d, cur, [('nivel_curso', 'A1')], ctx)
    assert 'indef_imperf' not in s['temas'] and s['perfil']['espanol'] == 'mixto' and s['perfil']['nivel'] == 'B2'
    perfil.set_fields(d, cur, [('nivel', 'A1')], ctx)                   # после listo inferido не снимается
    assert s['temas']['presente']['bases'] == s['temas']['indefinido']['bases'] == ['inferido']

def test_espanol_by_level(ctx, cur):
    for nivel, esp in (('A1', 'ru'), ('A2', 'ru'), ('B1', 'mixto'), ('B2', 'es')):
        d = store.blank()
        perfil.set_fields(d, cur, [('nivel', nivel)], ctx)
        assert d.state['perfil']['espanol'] == esp
    d = store.blank()
    perfil.set_fields(d, cur, [('nivel', 'A1'), ('espanol', 'es')], ctx)
    assert d.state['perfil']['espanol'] == 'es'


def test_estado_da_objetivos(run):
    assert run("perfil", "set", "objetivos=vida,dele", "trabajo=medicina")[0] == 0
    assert {"objetivos: vida, dele", "trabajo: medicina"} <= set(run("estado")[1].splitlines())

def test_nivel_no_pisa_espanol_elegido(ctx, run):   # онбординг: espanol, выбранный раньше, остается
    assert run('perfil', 'set', 'espanol=es')[0] == 0
    assert run('perfil', 'set', 'nivel=A1')[0] == 0
    assert S(ctx)['perfil']['espanol'] == 'es'
