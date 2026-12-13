import pytest
from tutorlib import perfil, store
from tutorlib.codigos import TutorError

D0 = '2026-11-01T10:00:00Z'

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
    with pytest.raises(TutorError) as e:                                # после listo вверх - только по данным
        perfil.set_fields(d, cur, [('nivel', 'B2')], ctx)
    assert e.value.code == 11 and 'уровень не изменен' in str(e.value)
    perfil.set_fields(d, cur, [('nivel_curso', 'A1')], ctx)
    assert 'indef_imperf' not in s['temas'] and s['perfil']['espanol'] == 'mixto' and s['perfil']['nivel'] == 'B1'
    perfil.set_fields(d, cur, [('nivel', 'A1')], ctx)                   # после listo inferido не снимается
    assert s['temas']['presente']['bases'] == s['temas']['indefinido']['bases'] == ['inferido']
    assert (s['perfil']['nivel_tope'], s['perfil']['nivel_desde']) == ('B1', '2026-12-11T10:00:00Z')
    s['perfil']['nivel_desde'] = D0                                   # понижение и возврат дату уровня не сбрасывают
    perfil.set_fields(d, cur, [('nivel', 'B1')], ctx)                   # обратно до уже бывшего уровня - свободно
    assert s['perfil']['nivel_desde'] == D0
    with pytest.raises(TutorError):
        perfil.set_fields(d, cur, [('nivel', 'B2')], ctx)


def test_subir_por_datos(ctx, cur, monkeypatch):   # шаг вверх проходит только при sobre_umbral и только на один уровень
    d = store.blank()
    perfil.set_fields(d, cur, [('nivel', 'A1'), ('onboarding', 'listo')], ctx)
    monkeypatch.setattr(perfil.temas, 'nivel_info', lambda *a: {'nivel': 'A1', 'pct': 75, 'dom': 3, 'total': 4, 'dias': 30, 'dias_min': 20, 'sobre_umbral': True})
    with pytest.raises(TutorError):
        perfil.set_fields(d, cur, [('nivel', 'B1')], ctx)               # через ступень нельзя и при si
    perfil.set_fields(d, cur, [('nivel', 'A2')], ctx)
    assert d.state['perfil']['nivel'] == d.state['perfil']['nivel_tope'] == 'A2'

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


def test_sin_listo_no_evita_el_paso(ctx, cur):   # знакомство не закрыто, но практика началась: шлюз уже действует
    d = store.blank(); s = d.state
    perfil.set_fields(d, cur, [('nivel_curso', 'B2')], ctx)
    perfil.set_fields(d, cur, [('nivel', 'A1')], ctx)                   # расстановка: вниз и вверх свободно, потолок - текущий
    assert s['perfil']['nivel_tope'] == 'A1'
    perfil.temas.add_result(s, 'presente', 'ok', '2026-12-11T10:00:00Z', False, ctx.cfg, ctx.tz)
    for par in (('nivel', 'B2'), ('nivel_curso', 'B2'), ('nivel', 'A2')):
        with pytest.raises(TutorError):
            perfil.set_fields(d, cur, [par], ctx)
    assert s['perfil']['nivel'] == 'A1'


def test_prueba(ctx, run, cur):   # счет пишет репетитор, право на проверку и порог решает код
    assert run('perfil', 'set', 'nivel=A1', 'onboarding=listo')[0] == 0
    code, out = run('prueba', '28', '30')
    assert code == 11 and 'проверка не записана' in out                    # тем и дней с занятиями еще нет
    assert run('prueba', '5', '5')[0] == 10 and run('prueba', '31', '30')[0] == 10
    d = store.load(ctx)
    assert 'prueba' not in d.state['perfil']


def test_prueba_abre_el_nivel(ctx, run, cur, monkeypatch):   # сдана - уровень открыт; на новом уровне проверка заново
    from dataclasses import replace
    assert run('perfil', 'set', 'nivel=A1', 'onboarding=listo')[0] == 0
    object.__setattr__(ctx, 'cfg', replace(ctx.cfg, LEVEL_MIN_CHECKED=1, LEVEL_MIN_ACTIVOS=(8, 8, 8)))
    d = store.load(ctx)
    ids = [t.id for t in perfil.curriculum.vivos(cur, 'A1')]
    for tid in ids:   # четыре дня с занятиями, неделя между первым и последним верным
        d.state['temas'][tid] = {'estado': 'dominado', 'bases': [], 'res': [{'t': f'2026-12-{x:02d}T10:00:00Z', 'r': 'ok', 'pl': False} for x in (3, 4, 5, 11)]}
    d.state['perfil']['nivel_desde'] = '2026-12-01T10:00:00Z'
    store.commit(ctx, d)
    assert run('perfil', 'set', 'nivel=A2')[0] == 11                        # темы есть, проверки нет
    assert run('prueba', '20', '30') == (0, 'проверка: не сдана 20 из 30, повтор через 7 дн.\n')
    assert run('prueba', '30', '30')[0] == 11 and run('perfil', 'set', 'nivel=A2')[0] == 11   # повтор раньше недели закрыт
    d = store.load(ctx); d.state['perfil']['prueba']['t'] = '2026-12-04T10:00:00Z'; store.commit(ctx, d)
    assert run('prueba', '24', '30') == (0, 'проверка: сдана 24 из 30\n')
    assert run('prueba', '30', '30')[0] == 11                               # сданную на 80-89% не пересдают ради ускорения
    assert run('perfil', 'set', 'nivel=A2')[0] == 11                        # дней с занятиями 4 из 8
    d = store.load(ctx); d.state['perfil']['prueba']['ok'] = 27; store.commit(ctx, d)
    assert run('perfil', 'set', 'nivel=A2')[0] == 0                         # 90%: хватает половины дней
    assert 'prueba' not in store.load(ctx).state['perfil']
