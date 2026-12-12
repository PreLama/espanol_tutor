import json, unicodedata
from dataclasses import replace
import pytest
from tutorlib import curriculum

def test_load_fixture(cur):
    assert len(cur) == 10 and cur['indef_imperf'].requiere == ('indefinido', 'imperfecto')
    assert cur['ser_estar'].alias == ('ser/estar',) and cur['presente'].tipo == 'tiempo'
    assert cur['presente'].ru_trampas is None and cur['indef_imperf'].ru_trampas
    assert cur['pasado_simple'].deprecated and cur['pasado_simple'].reemplazo == 'indefinido'
    assert not cur['presente'].deprecated and cur['presente'].reemplazo is None

def test_load_rejects_unknown_key(tmp_path):
    p = tmp_path / 't.json'
    p.write_text(json.dumps([{'id': 'x', 'es': 'x', 'ru': 'x', 'nivel': 'A1', 'tipo': 'tiempo',
                              'suma': 'x', 'fuente': 'x', 'requires': []}]), encoding='utf-8')
    with pytest.raises(TypeError):
        curriculum.load(p)

def test_resolve(cur):
    assert curriculum.resolve(cur, 'presente') == 'presente'
    assert curriculum.resolve(cur, 'pasado_simple') == 'indefinido'
    assert curriculum.resolve(cur, 'nope') is None and curriculum.resolve(cur, 'p:mercado') is None
    old = replace(cur['presente'], id='a', deprecated=True, reemplazo='pasado_simple')
    assert curriculum.resolve({**cur, 'a': old}, 'a') == 'indefinido'                  # цепочка
    assert curriculum.resolve({**cur, 'a': replace(old, reemplazo='a')}, 'a') is None   # цикл

def test_buscar_alias_ru_nfd(cur):
    b = lambda q: curriculum.buscar(cur, {}, q, 5)
    assert b('ser/estar') == ['ser_estar']
    assert b('pretérito perfecto simple') == ['indefinido']
    assert b(unicodedata.normalize('NFD', 'PRETÉRITO perfecto simple')) == ['indefinido']
    assert b('preterito perfecto simple') == b('PRETERITO perfecto simple') == ['indefinido']   # без ударений
    assert b('неправильные') == b('НЕПРАВИЛЬНЫЕ ФОРМЫ') == ['indefinido_irreg']
    assert b('imperfecto indefinido') == ['indef_imperf']                 # слова в любом порядке

def test_buscar_ranking_limit_deprecated(cur):
    assert curriculum.buscar(cur, {}, 'indefinido', 5) == ['indefinido', 'indefinido_irreg', 'indef_imperf']
    assert curriculum.buscar(cur, {}, 'indefinido', 2) == ['indefinido', 'indefinido_irreg']
    assert 'pasado_simple' not in curriculum.buscar(cur, {}, 'pasado simple', 5)   # deprecated не ищется
    assert curriculum.buscar(cur, {}, 'zzzz', 5) == []
    assert curriculum.buscar(cur, {}, '   ', 5) == []

def test_buscar_personal(cur):
    pers = {'p:mercado': {'es': 'En el mercado', 'ru': 'На рынке', 'nivel': 'A1', 't': '2026-12-11T10:00:00Z'}}
    assert curriculum.buscar(cur, pers, 'mercado', 5) == curriculum.buscar(cur, pers, 'рынке', 5) == ['p:mercado']
