from datetime import date
import pytest
from tutorlib import errores, store, temas

T = '2026-12-11T10:00:00Z'
def S(ctx): return store.load(ctx).state
def E(ctx): return [(e['sub'], e['tema']) for e in store.load(ctx).errores]

def test_resultado_error_extra_one_lock(ctx, run, monkeypatch):
    calls, real = [], store.write_cycle
    monkeypatch.setattr(store, 'write_cycle', lambda *a, **k: calls.append(1) or real(*a, **k))
    code, out = run('resultado', 'indefinido', 'fallo', '--error', 'forma', 'uso', '--extra', 'ortografia')
    assert (code, out.strip(), len(calls)) == (0, 'записано: indefinido fallo, статус visto, ошибок 3', 1)
    assert S(ctx)['temas']['indefinido']['res'] == [{'t': T, 'r': 'fallo', 'pl': False}]
    assert store.load(ctx).errores == [{'t': T, 'sub': s, 'tema': tm, 'clase_id': None} for s, tm in
                                       (('forma', 'indefinido'), ('uso', 'indefinido'), ('ortografia', None))]

def test_resultado_bad_calls(run, tdir):
    for args, hint in ((['nope', 'ok'], 'tema buscar'),
                       (['presente', 'fallo', '--error', 'mal'], 'concordancia'),
                       ):
        code, out = run('resultado', *args)
        assert code == 10 and hint in out, args
    assert not (tdir / '.tutor' / 'state.json').exists()

def test_bloque_ok_con_errores_de_tema(ctx, run):   # блок сдан на 80%, ошибки темы пишутся с темой
    assert run('resultado', 'imperfecto', 'ok', '--error', 'eleccion_tiempo')[0] == 0
    assert E(ctx) == [('eleccion_tiempo', 'imperfecto')]

I = ('--item', 'x ___', '--clave', 'x', '--respuesta', 'y')

def test_placement_no_se_sin_subtipo(ctx, run):   # «не знаю» в лесенке: fallo без ошибки в журнале
    run('perfil', 'set', 'nivel_curso=A1')
    assert run('resultado', 'presente', 'fallo', '--placement', *I)[0] == 0
    assert run('resultado', 'ser_estar', 'pista', '--placement', *I)[0] == 0
    assert [r['r'] for k in ('presente', 'ser_estar') for r in S(ctx)['temas'][k]['res']] == ['fallo', 'pista']
    assert E(ctx) == []

def test_resultado_old_id_and_personal(ctx, run):
    pid = store.write_cycle(ctx, lambda d: temas.ensure_personal(d.state, 'En el mercado', None, 'A1', T))[0]
    assert run('resultado', 'pasado_simple', 'ok')[1].strip() == 'записано: indefinido ok, статус visto'
    assert run('resultado', pid, 'ok')[0] == 0
    code, out = run('resultado', pid, 'ok', '--placement', *I)
    assert code == 10 and 'лесенк' in out and len(S(ctx)['temas'][pid]['res']) == 1

def test_placement_then_final_perfil(ctx, run):
    run('perfil', 'set', 'nivel_curso=A2')                                 # A1: visto inferido
    store.write_cycle(ctx, lambda d: temas.on_clase(d.state, 'indefinido'))  # было на уроке
    assert run('resultado', 'por_para', 'ok', '--placement', *I)[0] == 0
    assert run('resultado', 'indefinido', 'fallo', '--placement', *I, '--error', 'forma')[0] == 0
    assert run('resultado', 'imperfecto', 'pista', '--placement', *I, '--error', 'uso')[0] == 0
    t = S(ctx)['temas']
    assert [(t[k]['estado'], t[k]['bases']) for k in ('por_para', 'indefinido', 'imperfecto')] == [
        ('visto', ['probado']), ('visto', ['clase']), ('nuevo', [])]
    assert E(ctx) == [('forma', 'indefinido'), ('uso', 'imperfecto')]
    run('perfil', 'set', 'nivel=A2', 'onboarding=listo')                   # итог лесенки
    t = S(ctx)['temas']
    assert (t['imperfecto']['estado'], t['saludar']['bases']) == ('nuevo', ['inferido'])

def test_final_level_below_course(ctx, run):
    run('perfil', 'set', 'nivel_curso=B1')                                 # A1 и A2: visto inferido
    assert S(ctx)['temas']['indefinido']['bases'] == ['inferido']
    run('perfil', 'set', 'nivel=A1', 'onboarding=listo')
    t = S(ctx)['temas']
    assert [(t[k]['estado'], t[k]['bases']) for k in ('presente', 'indefinido')] == [('nuevo', [])] * 2

def test_error_command(ctx, run):
    code, out = run('error', 'concordancia', 'forma@indefinido', 'lexico@pasado_simple')
    assert (code, out.strip()) == (0, 'записано ошибок: 3')
    assert E(ctx) == [('concordancia', None), ('forma', 'indefinido'), ('lexico', 'indefinido')]
    assert 'indefinido' not in S(ctx)['temas']                             # статус не трогается
    pid = store.write_cycle(ctx, lambda d: temas.ensure_personal(d.state, 'En el mercado', None, 'A1', T))[0]
    assert run('error', f'calco@{pid}')[0] == 0
    for bad, hint in ((['forma@nope'], 'tema buscar'), (['mal'], 'concordancia'),
                      (['forma', 'mal'], 'concordancia'), (['forma@'], 'tutor error подтип')):
        code, out = run('error', *bad)
        assert code == 10 and hint in out, bad
    assert len(store.load(ctx).errores) == 4

def test_por_tema_por_subtipo(ctx, cur):
    d = store.blank()
    errores.add(d, [('forma', 'pasado_simple'), ('uso', 'indefinido'), ('lexico', None)], T, None)
    errores.add(d, [('forma', 'indefinido')], '2026-11-01T10:00:00Z', 'c1')
    errores.add(d, [('regimen', 'presente')], '2026-11-27T02:30:00Z', None)  # 03:30 в Мадриде: еще 26-е
    errores.add(d, [('calco', 'saludar')], '2026-11-27T03:30:00Z', None)     # 04:30: уже 27-е
    desde, h = date(2026, 11, 27), ctx.cfg.DAY_START_H
    assert errores.por_tema(d, desde, ctx.tz, h) == {'pasado_simple': 1, 'indefinido': 1, 'saludar': 1}
    assert errores.por_tema(d, desde, ctx.tz, h, cur) == {'indefinido': 2, 'saludar': 1}
    assert errores.por_subtipo(d) == {'forma': 2, 'uso': 1, 'lexico': 1, 'regimen': 1, 'calco': 1}
    assert errores.por_subtipo(d, desde, ctx.tz, h) == {'forma': 1, 'uso': 1, 'lexico': 1, 'calco': 1}
    with pytest.raises(TypeError):   # день без пояса считался бы по системному
        errores.por_subtipo(d, desde)
