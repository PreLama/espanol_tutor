import copy
import dataclasses
from datetime import datetime, timedelta, timezone
from dataclasses import replace
import pytest
from tutorlib.codigos import TutorError
from tutorlib import curriculum, store, temas

D10, D11 = '2026-12-10T10:00:00Z', '2026-12-11T10:00:00Z'
NIGHT = '2026-12-11T02:30:00Z'          # 03:30 в Мадриде, до 04:00: еще 10-е
OK = {'t': D11, 'r': 'ok', 'pl': False}
NOW, UTC = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc), timezone.utc
# четыре верных блока с разрывом в неделю: «уверенно» по результатам, а не по записанному estado
PRUEBA = {'t': '2026-12-11T09:00:00Z', 'ok': 24, 'de': 30, 'nivel': 'A2'}   # переходная проверка сдана на 80%
DOM = [dict(OK, t=f'2026-12-{d:02d}T10:00:00Z') for d in (3, 4, 5, 11)]

def st(nivel=None):
    s = store.blank().state
    s['perfil']['nivel'] = nivel
    return s

@pytest.fixture
def add(ctx):
    return lambda s, tid, r, t=D11, pl=False: temas.add_result(s, tid, r, t, pl, ctx.cfg, ctx.tz)

def test_practicando_and_pista(add):
    s = st()
    assert [add(s, 'presente', r) for r in ('pista', 'pista', 'ok')] == ['visto', 'visto', 'practicando']   # блок практики - уже не nuevo

def test_dominado_two_days_and_rollback(add):
    s = st()
    assert [add(s, 'presente', 'ok', t) for t in (D10, D10, D10, NIGHT)][-1] == 'practicando'
    assert add(s, 'presente', 'ok', D11) == 'practicando'   # соседние дни: забывание не проверено
    assert add(s, 'presente', 'ok', '2026-12-17T10:00:00Z') == 'dominado'   # через неделю
    s2 = st()   # 03:50 и 04:10 - разные дни ученика, но не разрыв
    assert [add(s2, 'presente', 'ok', t) for t in ('2026-12-10T02:50:00Z', '2026-12-10T02:51:00Z', '2026-12-10T02:52:00Z', '2026-12-10T03:10:00Z')][-1] == 'practicando'
    assert add(s, 'presente', 'fallo') == 'dominado'        # 1 неверный из последних 3
    assert add(s, 'presente', 'pista') == 'practicando'     # 2 из 3: откат
    assert add(s, 'presente', 'ok') == 'practicando'        # 3 верных из последних 5

def test_placement_bases(add):
    s = st()
    s['temas']['presente'] = {'estado': 'visto', 'bases': ['clase', 'inferido'], 'res': []}
    s['temas']['saludar'] = {'estado': 'visto', 'bases': ['inferido'], 'res': []}
    assert add(s, 'ser_estar', 'ok', pl=True) == 'visto' and s['temas']['ser_estar']['bases'] == ['probado']
    assert add(s, 'presente', 'fallo', pl=True) == 'visto' and s['temas']['presente']['bases'] == ['clase']
    assert add(s, 'saludar', 'pista', pl=True) == 'nuevo' and s['temas']['saludar']['bases'] == []
    assert add(s, 'saludar', 'fallo') == 'visto' and temas.practicada(s['temas']['saludar'])   # блок практики, не лесенка

def test_on_clase_zona_luego(cur):
    s = st('A2')
    temas.luego_add(s, 'subj_presente', D11)
    temas.luego_add(s, 'subj_presente', D11)
    assert s['luego'] == [{'tema': 'subj_presente', 't': D11}] and 'subj_presente' not in s['temas']
    assert temas.zona(s, cur, 'indefinido', 'A2') == (False, ['presente'])
    assert temas.zona(s, cur, 'indef_imperf', 'B1') == (False, ['indefinido', 'imperfecto'])
    assert temas.zona(dict(s, temas={'indef_imperf': {'estado': 'visto', 'bases': ['clase'], 'res': []}}), cur, 'indef_imperf', 'B1') == (True, ['indefinido', 'imperfecto'])   # начатую тему предпосылки не держат
    temas.on_clase(s, 'presente')
    assert temas.zona(s, cur, 'indefinido', 'A2') == (True, []) and temas.zona(s, cur, 'subj_presente', 'A2') == (False, [])
    assert temas.luego_listos(s, cur, 'A2') == [] and temas.luego_listos(s, cur, 'B1') == ['subj_presente']
    temas.on_clase(s, 'subj_presente')
    assert s['temas']['subj_presente']['estado'] == 'visto' and s['luego'] == []
    s['temas']['por_para'] = {'estado': 'practicando', 'bases': [], 'res': []}
    temas.on_clase(s, 'por_para')                           # без recompute: тот дал бы visto
    assert s['temas']['por_para'] == {'estado': 'practicando', 'bases': ['clase'], 'res': []}

def test_nivel_info(cfg, cur):
    c2, s = replace(cfg, LEVEL_MIN_CHECKED=2, LEVEL_MIN_ACTIVOS=(4, 4, 4)), st('A2')
    s['perfil']['prueba'] = dict(PRUEBA)
    assert temas.nivel_texto(temas.nivel_info(st(), cur, c2, NOW, UTC)) == 'уровень не задан'
    s['temas']['indefinido'] = {'estado': 'dominado', 'bases': [], 'res': [dict(OK, r='fallo')]}  # recompute дал бы nuevo
    s['personales']['p:x'] = {'es': 'x', 'ru': None, 'nivel': 'A2', 't': D11}
    s['temas']['p:x'] = {'estado': 'dominado', 'bases': [], 'res': DOM}   # личная не считается
    i = temas.nivel_info(s, cur, c2, NOW, UTC)
    assert (i['checked'], i['pct'], temas.nivel_texto(i)) == (1, None, 'в работе: A2')
    s['temas']['imperfecto'] = {'estado': 'dominado', 'bases': ['probado'], 'res': [OK]}   # записанному estado не верим: один ok - не «уверенно»
    s['temas']['indefinido']['res'] = DOM
    i = temas.nivel_info(s, cur, c2, NOW, UTC)        # тем A2 четыре: deprecated pasado_simple не входит
    assert (i['pct'], i['sobre_umbral'], temas.nivel_texto(i)) == (25, False, 'A2: уверенно 1 из 4 тем')
    for tid in ('imperfecto', 'por_para'):
        s['temas'][tid] = {'estado': 'dominado', 'bases': [], 'res': DOM}
    assert temas.nivel_info(s, cur, c2, NOW, UTC)['sobre_umbral']                      # 75 > 70
    assert not temas.nivel_info(s, cur, replace(c2, LEVEL_UP_PCT=75), NOW, UTC)['sobre_umbral']   # граница строгая
    alto = {k: replace(t, nivel='B2') for k, t in cur.items() if t.nivel == 'A2'}
    s['perfil']['nivel'] = 'B2'
    i = temas.nivel_info(s, alto, c2, NOW, UTC)
    assert i['pct'] == 75 and not i['sobre_umbral']                           # выше B2 уровня нет

def test_personal_resolve_id_canon(cur, ctx):
    s = st()
    pid = temas.ensure_personal(s, 'En el mercado', 'На рынке', 'A1', D10)
    assert pid.startswith('p:') and temas.ensure_personal(s, 'en el mercado', None, 'A2', D11) == pid
    assert s['personales'] == {pid: {'es': 'En el mercado', 'ru': 'На рынке', 'nivel': 'A1', 't': D10}}
    assert temas.resolve_id(s, cur, pid) == pid and temas.resolve_id(s, cur, 'p:otro') is None
    assert temas.resolve_id(s, cur, 'pasado_simple') == 'indefinido' and temas.resolve_id(s, cur, 'nope') is None
    s['temas']['pasado_simple'] = {'estado': 'practicando', 'bases': ['clase'], 'res': [OK, OK]}
    s['temas']['indefinido'] = {'estado': 'visto', 'bases': ['inferido'], 'res': []}
    s['luego'] = [{'tema': 'pasado_simple', 't': D10}]
    s['clases'] = [{'id': 'c1', 't': D10, 'temas': ['pasado_simple']}]
    temas.canon(s, cur, ctx.cfg, ctx.tz)
    assert s['temas'] == {'indefinido': {'estado': 'practicando', 'bases': ['clase', 'inferido'], 'res': [OK, OK]}}
    assert s['luego'][0]['tema'] == 'indefinido' and s['clases'][0]['temas'] == ['indefinido']
def test_tema_buscar_lines(ctx, run):
    def seed(d):
        d.state['perfil']['nivel'] = 'A2'
        temas.on_clase(d.state, 'presente')
        temas.ensure_personal(d.state, 'En el mercado', None, 'A1', D11)
    store.write_cycle(ctx, seed)
    code, out = run('tema', 'buscar', 'indefinido')
    assert code == 0 and out.splitlines() == [
        'indefinido | Pretérito indefinido / Прошедшее завершенное | A2 | nuevo | в зоне | объем: x',
        'indefinido_irreg | Indefinido: formas irregulares / Неправильные формы indefinido | A2 | nuevo | рано: нужны indefinido',
        'indef_imperf | Indefinido o imperfecto / Indefinido или imperfecto | B1 | nuevo | рано: уровень B1; нужны indefinido, imperfecto'
        ' | ловушка: в русском одно прошедшее время, поэтому выбор между indefinido и imperfecto непривычен']
    assert run('tema', 'buscar', 'presente')[1].splitlines()[0] == (
        'presente | Presente de indicativo / Настоящее время | A1 | visto (clase) | было на уроке | в зоне | объем: x')
    store.write_cycle(ctx, lambda d: temas.add_result(d.state, 'presente', 'ok', D11, True, ctx.cfg, ctx.tz))   # лесенка - не практика
    assert 'практика была' not in run('tema', 'buscar', 'presente')[1]
    store.write_cycle(ctx, lambda d: temas.add_result(d.state, 'presente', 'fallo', D11, False, ctx.cfg, ctx.tz))
    assert run('tema', 'buscar', 'presente')[1].splitlines()[0].startswith(
        'presente | Presente de indicativo / Настоящее время | A1 | practicando (clase, probado) | было на уроке | практика была | в зоне')
    line = run('tema', 'buscar', 'en', 'el', 'mercado')[1].splitlines()[0]
    assert line.startswith('p:') and line.endswith(' | En el mercado | A1 | nuevo | в зоне')
    code, out = run('tema', 'buscar', 'xyzzy')
    assert (code, out.strip()) == (0, 'совпадений нет')

def test_luego_add_cli(ctx, run):
    assert run('luego', 'add', 'subj_presente')[0] == 0
    assert run('luego', 'add', 'pasado_simple')[1].startswith('в «на потом»: indefinido')   # старый id
    for bad in ('p:mercado', 'nope'):
        code, out = run('luego', 'add', bad)
        assert code == 10 and 'tema buscar' in out
    s = store.load(ctx).state
    assert [x['tema'] for x in s['luego']] == ['subj_presente', 'indefinido'] and s['temas'] == {}

def test_estados_deprecated_and_personal(cur_sint):
    cur = {**cur_sint, "viejo": dataclasses.replace(cur_sint["presente"], id="viejo", deprecated=True, reemplazo="presente")}
    state = store.blank().state
    state["temas"]["viejo"] = {"estado": "practicando", "bases": ["clase"], "res": []}
    state["personales"]["p:tapas"] = {"es": "tapas", "ru": "тапас", "nivel": "A1", "t": "2026-12-11T10:00:00Z"}
    e = temas.estados(state, cur)
    assert "viejo" not in e and e["presente"] == "practicando" and e["p:tapas"] == "nuevo" and len(e) == 8

def test_canon_fusion_pierde_estado_sin_resultados(cur, ctx):   # recompute после слияния, повторы в clases и luego убраны
    s = st()
    s['temas']['pasado_simple'] = {'estado': 'dominado', 'bases': [], 'res': [dict(OK, r='fallo')] * 3}   # откат
    s['temas']['indefinido'] = {'estado': 'visto', 'bases': ['clase'], 'res': [OK]}
    s['luego'] = [{'tema': 'pasado_simple', 't': D10}, {'tema': 'indefinido', 't': D11}]
    s['clases'] = [{'id': 'c1', 't': D10, 'temas': ['pasado_simple', 'indefinido']}]
    temas.canon(s, cur, ctx.cfg, ctx.tz)
    e = s['temas']['indefinido']
    assert [x['r'] for x in e['res']] == ['fallo'] * 3 + ['ok'] and e['estado'] == 'practicando'   # max был dominado
    assert [x['tema'] for x in s['luego']] == ['indefinido'] and s['clases'][0]['temas'] == ['indefinido']

def test_lectura_por_id_viejo(cur):   # nivel_info, zona и _faltan читают запись под старым id
    s = st('A2')
    s['temas']['pasado_simple'] = {'estado': 'dominado', 'bases': [], 'res': DOM}
    assert temas.nivel_info(s, cur, replace(cfg_min(), LEVEL_MIN_CHECKED=1), NOW, UTC)['dom'] == 1
    assert temas._estado(s, cur, 'indefinido') == 'dominado' and temas._estado(s, cur, 'pasado_simple') == 'dominado'
    cur2 = {**cur, 'indefinido_irreg': replace(cur['indefinido_irreg'], requiere=('pasado_simple',))}
    assert temas.zona(s, cur2, 'indefinido_irreg', 'A2') == (True, [])

def cfg_min():
    import tutor
    return tutor.config()

def test_nivel_info_umbral(cfg, cur):
    i = temas.nivel_info(st('A2'), cur, cfg, NOW, UTC)
    assert (i['total'], i['umbral']) == (4, 3) and temas.nivel_info(st(), cur, cfg, NOW, UTC)['umbral'] is None   # 3 из 4 = 75 > 70

def test_zona_personal_y_choque_de_slug(cur):
    s = st('A1')
    pid = temas.ensure_personal(s, 'Los viajes', None, 'B1', D11)
    assert temas.zona(s, cur, pid, 'A1') == (False, []) and temas.zona(s, cur, pid, 'B1') == (True, [])
    assert temas.zona(s, cur, pid, None) == (False, [])   # без уровня - A1
    with pytest.raises(TutorError):
        temas.ensure_personal(s, 'Los víajes', None, 'A1', D11)
    assert temas.ensure_personal(s, ' los  VIAJES', None, 'A1', D11) == pid


def test_buscar_da_ru_trampas(run, ctx):
    t = next(t for t in curriculum.load(ctx.curriculum_path).values() if t.ru_trampas)
    assert t.ru_trampas in run("tema", "buscar", t.es)[1]


def test_personal_id_con_slug_antiguo():   # id, записанный до «ñ -> ny», находится по названию
    s = st()
    s["personales"]["p:senales"] = {"es": "Señales", "ru": None, "nivel": "A2", "t": D10}
    assert temas.personal_id(s, "señales") == ("p:senales", False)
    assert temas.personal_id(s, "año") == ("p:anyo", False)



def test_nivel_info_dias_prueba_y_fecha(cfg, cur):   # аудит темпа: дни с занятиями, переходная проверка, отсечка по дате уровня, давность
    c2, s = replace(cfg, LEVEL_MIN_CHECKED=1, LEVEL_MIN_ACTIVOS=(8, 8, 8)), st('A2')
    for tid in ('indefinido', 'imperfecto', 'por_para'):
        s['temas'][tid] = {'estado': 'dominado', 'bases': [], 'res': DOM}
    info = lambda now=NOW: temas.nivel_info(s, cur, c2, now, UTC)
    i = info()
    assert (i['dom'], i['dias'], i['dias_min'], i['prueba_lista'], i['sobre_umbral']) == (3, 4, 8, True, False)   # половина дней: проверка открыта
    assert temas.prueba_texto(i) == 'si' and not temas.nivel_info(s, cur, replace(c2, LEVEL_MIN_ACTIVOS=(10, 10, 10)), NOW, UTC)['prueba_lista']
    s['perfil']['prueba'] = dict(PRUEBA, ok=20)                             # 66%: не сдана, повтор через неделю
    i = info()
    assert (i['prueba_lista'], i['sobre_umbral'], temas.prueba_texto(i)) == (False, False, 'не сдана 20 из 30, повтор через 7 дн.')
    assert info(NOW + timedelta(days=7))['prueba_lista']
    s['perfil']['prueba'] = dict(PRUEBA)                                    # 80%: сдана, но дней с занятиями 4 из 8
    i = info()
    assert (i['prueba_lista'], i['sobre_umbral'], temas.prueba_texto(i)) == (False, False, 'сдана 24 из 30')
    s['perfil']['prueba'] = dict(PRUEBA, ok=27)                             # 90%: способному ученику дней нужно вдвое меньше
    i = info()
    assert (i['dias_min'], i['sobre_umbral']) == (4, True)
    for mala in (dict(PRUEBA, ok=27, nivel='A1'), dict(PRUEBA, ok=27, t='2026-09-01T10:00:00Z'), {'ok': 0, 'de': 0}, 'x'):
        s['perfil']['prueba'] = mala                                        # чужого уровня, давняя, испорченная - как несданная
        i = info()
        assert (i['aprobada'], i['sobre_umbral'], i['prueba_lista']) == (False, False, True)
    s['perfil']['prueba'] = dict(PRUEBA, ok=27)
    assert info(NOW + timedelta(days=91))['dom'] == 0                       # последний верный блок старше 90 дней
    s['temas']['indefinido']['res'] = DOM + [dict(OK, pl=True, t='2026-12-01T10:00:00Z')]
    assert info()['dias'] == 4                                              # лесенка - не день занятий
    s['perfil']['nivel_desde'] = '2026-12-04T12:00:00Z'                     # блоки до уровня его не закрывают и в дни не идут
    i = info()
    assert (i['dom'], i['dias']) == (0, 2)


def test_dominado_con_practica_diaria(add):   # восемь дней подряд по блоку: неделя есть, хотя в окне из 5 ее нет
    s = st()
    est = [add(s, 'presente', 'ok', f'2026-12-{d:02d}T10:00:00Z') for d in range(1, 9)]
    assert est[-2:] == ['practicando', 'dominado']
    s2 = st()
    add(s2, 'presente', 'ok', '2026-12-01T10:00:00Z')
    for d in (2, 3):                                                        # провал обрывает серию: старые верные в разрыв не идут
        add(s2, 'presente', 'fallo', f'2026-12-{d:02d}T10:00:00Z')
    assert [add(s2, 'presente', 'ok', f'2026-12-09T1{h}:00:00Z') for h in range(5)][-1] == 'practicando'


def test_canon_renombra_sin_fusion(cur, ctx):   # запись под старым id, новой нет: переезжает целиком
    s = st()
    viejo = {'estado': 'practicando', 'bases': ['clase'], 'res': [OK]}
    s['temas']['pasado_simple'] = dict(viejo)
    temas.canon(s, cur, ctx.cfg, ctx.tz)
    assert 'pasado_simple' not in s['temas'] and s['temas']['indefinido'] == viejo


def test_tema_buscar_texto_malo(run, ru_line):
    code, out = run('tema', 'buscar', '--', 'a' * 300)
    assert code == 10 and 'длиннее' in ru_line(out, 10)


def test_dominado_serie_en_un_dia(add):   # серия блоков: три верных за занятие и один через неделю - еще не «уверенно»
    s = st()
    assert [add(s, 'presente', 'ok', t) for t in (D10, D10, D10, '2026-12-17T10:00:00Z')][-1] == 'practicando'
    assert add(s, 'presente', 'ok', '2026-12-18T10:00:00Z') == 'dominado'   # третий день


def test_falta_dominado(add, ctx):   # подсказка «до уверенно» называет ровно то, чего не хватает recompute
    falta = lambda s: temas.falta_dominado(s['temas']['presente'], ctx.cfg, ctx.tz, NOW)
    s = st()
    assert [add(s, 'presente', r) for r in ('pista', 'pista', 'ok')][-1] == 'practicando'
    assert falta(s) == 'до уверенно: верных блоков еще 3, дней с верным блоком еще 2, последний верный не раньше 18.12 11:00'
    s = st()
    assert [add(s, 'presente', 'ok', f'2026-12-{d:02d}T10:00:00Z') for d in (8, 9, 10, 11)][-1] == 'practicando'
    assert falta(s) == 'до уверенно: последний верный не раньше 15.12 11:00'   # не хватает только недели
    s2 = copy.deepcopy(s)
    assert add(s2, 'presente', 'ok', '2026-12-15T09:59:00Z') == 'practicando'   # минутой раньше - еще нет
    assert add(s, 'presente', 'ok', '2026-12-15T10:00:00Z') == 'dominado'       # в названный срок - уверенно
    assert falta(s) is None and temas.falta_dominado({'estado': 'visto', 'res': []}, ctx.cfg, ctx.tz, NOW) is None
