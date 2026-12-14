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
    d2.state['temas']['presente'] = {'estado': 'visto', 'bases': ['probado'], 'res': [{'t': T, 'r': 'ok', 'pl': True, 'q': 'x'}]}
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


@pytest.fixture
def cur_real():   # полный справочник: темам лесенки нужны группы и типы
    from conftest import REPO
    from tutorlib import curriculum
    return curriculum.load(REPO / 'curriculum' / 'temas.json')


def _lesenka(cur, nivel, *res, s=None):   # res - строки «уровень ok|f»; темы - первые из списка лесенки, как у репетитора
    if s is None:
        s = store.blank().state
        if nivel:
            s['perfil']['nivel'] = nivel
    for r in res:
        ls = perfil.lesenka(s, cur)
        assert ls['sig'] == r.split()[0], (r, ls['sig'])
        tid = ls['libres'][0]
        n = len(ls['rows']) + 1
        s['temas'].setdefault(tid, {'estado': 'nuevo', 'bases': [], 'res': []})['res'].append(
            {'t': '2026-12-11T10:00:00Z', 'r': 'ok' if r.endswith('ok') else 'fallo', 'pl': True,
             'q': 'x', 'k': 'x', 'a': 'x', 'n': n})   # одно время на все: порядок держит n
    return perfil.lesenka(s, cur), s


def B(lv, *oks):   # блок уровня: 'ok'/'f' по порядку
    return [f'{lv} {x}' for x in oks]


def test_lesenka_por_bloques(cur_real):   # 5 из 5 - выше, 0-2 - ниже, 3-4 - еще 3, из 8 сдан при 6; уровень один раз
    ls, _ = _lesenka(cur_real, None)
    assert (ls['sig'], ls['nivel']) == ('A2', None)                                 # курс не назван - с A2
    ok5, f5 = ('ok',) * 5, ('f',) * 5
    ls, _ = _lesenka(cur_real, 'A2', *B('A2', *ok5), *B('B1', 'ok', 'f', 'f', 'f', 'f'))
    assert (ls['sig'], ls['nivel'], ls['pasa']) == (None, 'B1', {'A2': True, 'B1': False})
    ls, _ = _lesenka(cur_real, 'A2', *B('A2', 'ok', 'ok', 'ok', 'f', 'f'))
    assert (ls['sig'], ls['nivel']) == ('A2', None)                                 # 3 из 5 - дозапрос
    assert perfil.lesenka_texto(ls).startswith('лесенка: задание 6, блок уровня A2 (6 из 8)') and 'итог' not in perfil.lesenka_texto(ls)
    ls, _ = _lesenka(cur_real, 'A2', *B('A2', 'ok', 'ok', 'ok', 'f', 'f', 'ok', 'ok', 'ok'), *B('B1', *f5))
    assert (ls['sig'], ls['nivel']) == (None, 'B1')                                 # 6 из 8 - сдан
    ls, _ = _lesenka(cur_real, 'A2', *B('A2', 'ok', 'ok', 'ok', 'ok', 'f', 'f', 'f', 'f'), *B('A1', *ok5))
    assert (ls['sig'], ls['nivel']) == (None, 'A2')                                 # 4 из 8 - не сдан, A1 сдан
    ls, _ = _lesenka(cur_real, 'A1', *(x for lv in ('A1', 'A2', 'B1', 'B2') for x in B(lv, *ok5)))
    assert (ls['sig'], ls['nivel'], len(ls['rows'])) == (None, 'B2', 20)           # все сданы - B2
    ls, _ = _lesenka(cur_real, 'A2', *B('A2', *f5), *B('A1', *f5))
    assert (ls['sig'], ls['nivel']) == (None, 'A1')
    assert perfil.lesenka_texto(ls) == ('лесенка: закончена после 10 заданий, дальше рассказ, тема уровня A1; '
                                        'итог: A1 (A2 не сдан 0 из 5, A1 не сдан 0 из 5)')


def test_lesenka_escrito_decide_el_borde(cur_real):   # рассказ решает спорный блок и только между проверенными уровнями
    ok5 = ('ok',) * 5
    sp_f = ('ok', 'ok', 'ok', 'f', 'f', 'ok', 'ok', 'f')                    # 5 из 8 - не сдан, спорный
    sp_ok = ('ok', 'ok', 'ok', 'f', 'f', 'ok', 'ok', 'ok')                  # 6 из 8 - сдан, спорный
    E = lambda s, lv: s['perfil'].update(escrito={'t': 'x', 'nivel': lv, 'texto': 'x'})
    ls, s = _lesenka(cur_real, 'A2', *B('A2', *ok5), *B('B1', *sp_f))    # выше B1 не проверялось
    E(s, 'B2'); ls = perfil.lesenka(s, cur_real)
    assert ls['nivel'] == 'B1' and '(спорный)' in perfil.lesenka_texto(ls)
    ls, s = _lesenka(cur_real, 'A2', *B('A2', *sp_f), *B('A1', *ok5))    # A2 спорный, B1 не проверялся
    E(s, 'B1'); assert perfil.lesenka(s, cur_real)['nivel'] == 'A2'
    ls, s = _lesenka(cur_real, 'B2', *B('B2', 'f', 'f', 'f', 'f', 'f'), *B('B1', *sp_f), *B('A2', *ok5))
    assert ls['nivel'] == 'B1'
    E(s, 'B1'); ls = perfil.lesenka(s, cur_real)                           # B2 проверен - рассказ поднимает до него
    assert ls['nivel'] == 'B2' and '(спорный, решил рассказ)' in perfil.lesenka_texto(ls)
    ls, s = _lesenka(cur_real, 'A2', *B('A2', *ok5), *B('B1', *sp_ok), *B('B2', 'f', 'f', 'f', 'f', 'f'))
    assert ls['nivel'] == 'B2'
    E(s, 'A2'); assert perfil.lesenka(s, cur_real)['nivel'] == 'B1'        # слабый рассказ - B1 не сдан
    ls, s = _lesenka(cur_real, 'B1', *B('B1', *sp_ok), *B('B2', *ok5))     # выше сдано 5 из 5 - рассказ не опускает
    E(s, 'A2'); assert perfil.lesenka(s, cur_real)['nivel'] == 'B2'


def test_lesenka_viejas_filas_no_cuentan(cur_real):   # строки лесенки старой схемы (без текста задания) не в счет
    s = store.blank().state; s['perfil'].update(nivel='A2', onboarding='listo', nivel_tope='A2')
    for k, tid in enumerate(('subjuntivo_presente', 'futuro', 'ser_estar', 'por_para', 'presente')):
        s['temas'][tid] = {'estado': 'visto', 'bases': [], 'res': [{'t': f'2026-12-11T10:0{k}:00Z', 'r': 'ok', 'pl': True}]}
    ls = perfil.lesenka(s, cur_real)
    assert (ls['rows'], ls['nivel'], ls['sig']) == ([], None, 'A2')


def test_lesenka_temas(cur_real):   # темы: уровень блока, без проверенных групп, времен не больше двух в блоке
    s = store.blank().state; s['perfil']['nivel'] = 'A2'
    for k, tid in enumerate(('indefinido_imperfecto', 'perfecto')):
        perfil.lesenka_check(s, cur_real, tid)
        s['temas'][tid] = {'estado': 'nuevo', 'bases': [], 'res': [
            {'t': 'x', 'r': 'fallo', 'pl': True, 'q': 'x', 'k': 'x', 'a': 'x', 'n': k + 1}]}
    ls = perfil.lesenka(s, cur_real)
    assert not {'indefinido', 'imperfecto', 'perfecto_indefinido', 'participio'} & set(ls['libres'])   # группа проверена
    assert all(cur_real[t].tipo == 'gramatica' for t in ls['libres'])     # два времени в блоке уже есть
    assert 'acentuacion' not in ls['libres']                                # ударение в лесенке - описка, не точка
    for bad in ('indefinido', 'presente', 'por_para', 'subjuntivo_presente'):
        with pytest.raises(TutorError) as e:
            perfil.lesenka_check(s, cur_real, bad)
        assert e.value.code == 10 and 'уровень A2' in str(e.value)
    otro = store.blank().state; otro['perfil'].update(nivel='A2', nivel_desde='2026-12-01T10:00:00Z')
    assert perfil.lesenka(otro, cur_real)['libres'] != perfil.lesenka(store.blank().state | {'perfil': {'nivel': 'A2'}}, cur_real)['libres']


I = ('--item', 'Mi hermano ___ médico.', '--clave', 'es', '--respuesta', 'es')


def test_placement_en_resultado_y_tras_listo(ctx, run):
    run('perfil', 'set', 'nivel_curso=A1')
    code, out = run('resultado', 'presente', 'ok', '--placement')                # без задания и ответа - не записано
    assert code == 10 and '--item' in out
    code, out = run('resultado', 'indefinido', 'ok', '--placement', *I)          # не тот уровень - не записано
    assert code == 10 and 'уровень A1' in out
    for tid in ('presente', 'ser_estar', 'saludar'):
        code, out = run('resultado', tid, 'ok', '--placement', *I)
    assert code == 0 and 'задание 4, блок уровня A1 (4 из 5)' in out
    assert S(ctx)['temas']['presente']['res'][-1] | {'t': 0} == {'t': 0, 'r': 'ok', 'pl': True, 'q': I[1], 'k': 'es', 'a': 'es', 'n': 1, 'v': perfil.LESENKA_V}
    assert run('resultado', 'presente', 'fallo', '--placement', *I)[0] == 10     # presente уже был
    assert 'lesenka: лесенка: задание 4, блок уровня A1 (4 из 5)' in run('estado')[1]
    assert run('escrito', 'A1', '--texto', 'Hola.')[0] == 10                      # лесенка не закончена
    run('perfil', 'set', 'nivel=A1', 'onboarding=listo')
    code, out = run('resultado', 'presente', 'ok', '--placement', *I)
    assert code == 10 and 'знакомств' in out


def test_interrumpida_no_abre_el_paso(ctx, run, cur_real, monkeypatch):   # прерванная лесенка итог не доказала
    from tutorlib import curriculum
    monkeypatch.setattr(curriculum, 'load', lambda *_: cur_real)
    run('perfil', 'set', 'nivel_curso=A2')
    for _ in range(5):
        tid = perfil.lesenka(S(ctx), cur_real)['libres'][0]
        assert run('resultado', tid, 'ok', '--placement', *I)[0] == 0
    assert perfil.lesenka(S(ctx), cur_real)['nivel'] == 'B1'                      # B1 еще не проверен
    run('perfil', 'set', 'nivel=A2', 'onboarding=listo')
    run('resultado', 'presente', 'ok')                                            # блок практики
    assert run('perfil', 'set', 'nivel=B1')[0] == 11


def test_escrito(ctx, run, cur_real, monkeypatch):
    from tutorlib import curriculum
    monkeypatch.setattr(curriculum, 'load', lambda *_: cur_real)
    run('perfil', 'set', 'nivel_curso=B2')
    for r in ('fallo',) * 5:
        tid = perfil.lesenka(S(ctx), cur_real)['libres'][0]
        run('resultado', tid, r, '--placement', *I)
    for r in ('ok', 'ok', 'ok', 'fallo', 'fallo', 'ok', 'ok', 'ok'):              # B1 6 из 8 - сдан, спорный
        tid = perfil.lesenka(S(ctx), cur_real)['libres'][0]
        code, out = run('resultado', tid, r, '--placement', *I)
    assert 'дальше рассказ, тема уровня B2' in out
    assert run('escrito', 'A2', '--texto', '')[0] == 10
    code, out = run('escrito', 'A2', '--texto', 'El sábado fui al mercado y compré pan.')
    assert code == 0 and 'рассказ: A2; итог: B1' in out and '(спорный, решил рассказ)' in out
    assert S(ctx)['perfil']['escrito']['texto'] == 'El sábado fui al mercado y compré pan.'
    assert run('escrito', 'B1', '--texto', 'Otra vez.')[0] == 10                  # один раз


def test_repetir_tras_cambio_de_metodica(ctx, run, cur_real, monkeypatch):   # повтор лесенки - только после смены методики
    from tutorlib import curriculum
    monkeypatch.setattr(curriculum, 'load', lambda *_: cur_real)
    run('perfil', 'set', 'nombre=Ana', 'nivel_curso=A2')
    for _ in range(5):
        run('resultado', perfil.lesenka(S(ctx), cur_real)['libres'][0], 'ok', '--placement', *I)
    run('perfil', 'set', 'nivel=A2', 'onboarding=listo')
    run('resultado', 'presente', 'ok')                                            # блок практики
    code, out = run('perfil', 'set', 'onboarding=repetir')
    assert code == 11 and 'методики' in out                                       # методика та же - отказ
    assert 'lesenka_repetir: -' in run('estado')[1]
    monkeypatch.setattr(perfil, 'LESENKA_V', perfil.LESENKA_V + 1)               # методика сменилась
    assert 'lesenka_repetir: si' in run('estado')[1]
    assert run('perfil', 'set', 'onboarding=repetir', 'nivel=B1')[0] == 10
    code, out = run('perfil', 'set', 'onboarding=repetir')
    assert code == 0 and 'задание 1, блок уровня A2' in out                       # старые строки не в счет
    p = S(ctx)['perfil']
    assert perfil.onboarding(S(ctx)) == 'parcial' and perfil.anketa_faltan(S(ctx)) == [] and p['nivel'] == 'A2'
    for r in ('ok',) * 5 + ('ok',) * 5:                                           # A2 и B1 сданы
        code, out = run('resultado', perfil.lesenka(S(ctx), cur_real)['libres'][0], r, '--placement', *I)
        assert code == 0, out
    for r in ('fallo',) * 5:
        code, out = run('resultado', perfil.lesenka(S(ctx), cur_real)['libres'][0], r, '--placement', *I)
    assert 'итог: B2 (A2 сдан 5 из 5, B1 сдан 5 из 5, B2 не сдан 0 из 5)' in out   # итог - уровень работы
    assert run('escrito', 'B1', '--texto', 'Hola.')[0] == 0
    assert run('perfil', 'set', 'nivel=B2', 'onboarding=listo')[0] == 0          # итог новой лесенки - мимо шлюза
    assert S(ctx)['perfil']['nivel'] == 'B2' and 'lesenka_repetir: -' in run('estado')[1]
    assert run('perfil', 'set', 'onboarding=repetir')[0] == 11                   # второй раз по той же методике - нет


def test_repetir_abandonado(ctx, run, cur_real, monkeypatch):   # брошенный повтор: закрыть можно, уровень прежний, продолжить можно
    from tutorlib import curriculum
    monkeypatch.setattr(curriculum, 'load', lambda *_: cur_real)
    run('perfil', 'set', 'nivel_curso=A2')
    run('resultado', perfil.lesenka(S(ctx), cur_real)['libres'][0], 'ok', '--placement', *I)
    run('perfil', 'set', 'nivel=A2', 'onboarding=listo')
    monkeypatch.setattr(perfil, 'LESENKA_V', perfil.LESENKA_V + 1)
    run('perfil', 'set', 'onboarding=repetir')
    run('resultado', perfil.lesenka(S(ctx), cur_real)['libres'][0], 'ok', '--placement', *I)
    assert run('perfil', 'set', 'onboarding=listo')[0] == 0
    assert S(ctx)['perfil']['nivel'] == 'A2' and 'lesenka_repetir: si' in run('estado')[1]
    code, out = run('perfil', 'set', 'onboarding=repetir')
    assert code == 0 and 'задание 2' in out
