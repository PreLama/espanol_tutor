"""Файлы прогресса для ученика и панель (дизайн 5.7, 6.1)."""
import html
import os
import subprocess
import sys
import json
import unicodedata
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from tutorlib import bloque, cli, curriculum, dias, errores, lexico, memoria, store, temas, textin

WARNING = "Файл создается автоматически. Правки - через чат, ручные правки будут перезаписаны"
# те же слова, что у скилла progreso: «уверенно», «тренируем», «начаты»
ESTADO_RU = {"nuevo": "не начата", "visto": "начата", "practicando": "тренируем", "dominado": "уверенно"}
SUB_RU = {"forma": "форма слова", "uso": "употребление", "eleccion_tiempo": "выбор времени",
          "concordancia": "согласование", "regimen": "управление", "lexico": "лексика", "calco": "калька",
          "ortografia": "орфография"}
# что значит подтип и типичная ошибка русскоязычного: (пояснение, верно, ошибка)
SUB_INFO = {"forma": ("неверная форма слова", "yo sé", "yo sabo"),
            "uso": ("форма верная, но не к месту", "soy profesor", "estoy profesor"),
            "eleccion_tiempo": ("не то время", "ayer fui", "ayer he ido"),
            "concordancia": ("род и число не сошлись", "las casas blancas", "las casas blanco"),
            "regimen": ("не тот предлог при глаголе", "pienso en ti", "pienso de ti"),
            "lexico": ("похожее, но не то слово", "voy a la tienda", "voy al magazín"),
            "calco": ("дословно с русского", "tengo frío", "es frío para mí"),
            "ortografia": ("написание", "a ver", "aver")}
# «дай упражнения на ...»: винительный падеж
SUB_EN = {"forma": "формы слов", "uso": "употребление", "eleccion_tiempo": "выбор времени", "concordancia": "согласование",
          "regimen": "предлоги при глаголах", "lexico": "лексику", "calco": "кальки с русского", "ortografia": "орфографию"}
OBJ_RU = {"vida": "быт", "dele": "DELE/SIELE", "trabajo": "работа", "viajes": "путешествия"}
NOTA_NIVEL = "уровень по грамматике, не готовность к экзамену"
TIPO_RU = {"tiempo": "времена", "gramatica": "грамматика", "contraste": "контрасты", "funcion": "функции",
           "lectura": "чтение", "propia": "свои темы"}
GRUPOS = {"грамматика и времена": ("tiempo", "gramatica", "contraste"), "функции": ("funcion",), "чтение": ("lectura",)}
TABS = (("hoy", "Сегодня"), ("temas", "Темы"), ("errores", "Ошибки"), ("palabras", "Словарь"))
TABS_SERVIDO = (TABS[0], ("tarjetas", "Карточки"), *TABS[1:])   # страница сервера панели: повтор карточек
LISTA_MAX = 2000   # слов в списке статичной панели; весь словарь - поиском в панели сервера
MES_CORTO = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
DIAS_SEM = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
DIAS = ("день", "дня", "дней")
# цитата дня: (испанский, источник, перевод, русский аналог); скрипт выбирает запись по номеру дня, без скрипта - день сборки
CITAS = (("El que lee mucho y anda mucho, ve mucho y sabe mucho.", "Cervantes, Don Quijote II, 25",
          "Кто много читает и много странствует, тот много видит и много знает.", ""),
         ("Poco a poco se va lejos.", "Refrán", "Понемногу уходят далеко.", "Тише едешь - дальше будешь"),
         ("Más vale tarde que nunca.", "Refrán", "Лучше поздно, чем никогда.", ""))
GLIFO = {"nuevo": 0, "visto": 1, "practicando": 2, "dominado": 3}
# спрайт без xmlns: тест запрещает «://»; цвет глифа - currentColor от класса
SPRITE = ('<svg class="sprite" aria-hidden="true" focusable="false">'
          '<symbol id="i-chev" viewBox="0 0 12 12"><path d="M4.5 2.5l3.5 3.5-3.5 3.5" fill="none" stroke="currentColor"'
          ' stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></symbol>'
          '<symbol id="i-search" viewBox="0 0 16 16"><circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor"'
          ' stroke-width="1.5"/><path d="M10.5 10.5l3 3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></symbol>'
          '<symbol id="g0" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" stroke-width="1.5"/></symbol>'
          '<symbol id="g1" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" stroke-width="1.5"/>'
          '<path d="M8 8V1A7 7 0 0 1 14.06 11.5Z" fill="currentColor"/></symbol>'
          '<symbol id="g2" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" stroke-width="1.5"/>'
          '<path d="M8 8V1A7 7 0 1 1 1.94 11.5Z" fill="currentColor"/></symbol>'
          '<symbol id="g3" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7.5" fill="currentColor"/></symbol></svg>')
_TAB_CSS = "\n".join(
    f"#tab-{k}:checked ~ .tabrow [for=tab-{k}]{{background:var(--action);color:var(--on-action);font-weight:600}}\n"
    f"#tab-{k}:checked ~ .tabrow [for=tab-{k}] span{{color:var(--on-action);font-weight:400}}\n"
    f"#tab-{k}:focus-visible ~ .tabrow [for=tab-{k}]{{outline:2px solid var(--action);outline-offset:2px}}\n"
    f"#tab-{k}:checked ~ main #p-{k}{{display:block}}" for k, _ in TABS_SERVIDO)
_TAB_HC = "".join(f"#tab-{k}:checked ~ .tabrow [for=tab-{k}],#tab-{k}:checked ~ .tabrow [for=tab-{k}] span"
                  f"{{background:Highlight;color:HighlightText}}" for k, _ in TABS_SERVIDO)
# доли полосы слов: готовые классы на процент, разметка без style=
_FLEX = "".join(f".f{i}{{flex:{i}}}" for i in range(1, 101))
# токены цвета: только #rrggbb, светлая схема и темная; размеры и время - отдельный :root, тест цвета его не берет
CSS = """:root{--bg:#f0f0ed;--tile:#ffffff;--inset:#ebebe8;--text:#1d1d1f;--text2:#5b5e64;--line:#82858b;--action:#00539c;--on-action:#ffffff;--action-soft:#5289c6;--hard:#a37806;--today:#f4e3b5;--on-today:#1d1d1f;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#16181a;--tile:#1f2224;--inset:#2a2e31;--text:#ececec;--text2:#a9adb3;--line:#7d8187;--action:#89bbf6;--on-action:#0d1b2e;--action-soft:#517dae;--hard:#bc8d1f;--today:#f4e3b5;--on-today:#1d1d1f;color-scheme:dark}}
:root{--r-s:8px;--r-m:12px;--r-l:24px;--r-pill:999px;--fs-s:14px;--fs-m:16px;--fs-l:20px;--fs-xl:28px;--fs-xxl:48px;--dur-1:100ms;--dur-2:150ms;--dur-3:200ms;--dur-4:600ms;--ease:cubic-bezier(0.23,1,0.32,1);--cell:32px}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--text);padding:48px 32px;font-family:'Segoe UI Variable Text','Segoe UI',-apple-system,BlinkMacSystemFont,system-ui,sans-serif;font-size:var(--fs-m);line-height:24px}
.wrap{max-width:1120px;margin:0 auto}
h1{font-size:var(--fs-xxl);line-height:52px;font-weight:600;margin:0}
h2,h3,h4{font-size:var(--fs-m);line-height:24px;font-weight:600;margin:0}
p,dl,dd{margin:0}
.num{font-variant-numeric:tabular-nums}
.es{font-family:'Iowan Old Style','Charter',Georgia,serif}
.cap{font-size:var(--fs-s);line-height:20px;font-weight:400;color:var(--text2)}
.sprite{position:absolute;width:0;height:0;overflow:hidden}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
:focus-visible{outline:2px solid var(--action);outline-offset:2px}
.intro{margin-top:16px}
.stat{margin-top:4px}
.net{margin-top:12px;padding:8px 16px;border-radius:var(--r-s);background:var(--today);color:var(--on-today);font-size:var(--fs-s);line-height:20px}
.tile{background:var(--tile);border-radius:var(--r-m);padding:16px;display:flex;flex-direction:column;gap:12px;min-width:0}
.big{font-size:var(--fs-xl);line-height:32px;font-weight:600}
.huge{font-size:var(--fs-xxl);line-height:52px;font-weight:600}
.topic{font-size:var(--fs-xl);line-height:32px;font-weight:600;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.say{font-size:var(--fs-m);line-height:24px;color:var(--text)}
/* вкладки: radio до ряда и панелей, подписи - кнопки */
.tab-in{position:absolute;opacity:0;pointer-events:none}
.tabrow{display:flex;flex-wrap:wrap;align-items:center;gap:8px 24px;margin:32px 0}
.tabs{display:flex;flex-wrap:wrap;gap:8px}
.tabs label{display:inline-flex;align-items:center;gap:8px;height:44px;padding:0 16px;border-radius:var(--r-s);background:var(--tile);color:var(--text);font-size:var(--fs-m);line-height:24px;font-weight:400;cursor:pointer;user-select:none;transition:background-color var(--dur-2) var(--ease),transform var(--dur-1) var(--ease)}
.tabs label span{color:var(--text2)}
@media (hover:hover){.tabs label:hover{background:var(--inset)}}
.tabs label:active{transform:scale(0.97)}
.panel{display:none}
""" + _TAB_CSS + """
/* фильтры: выпадающий список, шеврон из спрайта */
.sel{position:relative;display:inline-flex;align-items:center}
.sel select{appearance:none;-webkit-appearance:none;height:44px;padding:0 36px 0 12px;border:1px solid var(--line);border-radius:var(--r-s);background:var(--tile);color:var(--text);font-family:inherit;font-size:var(--fs-m);line-height:24px;cursor:pointer;max-width:100%}
.sel svg{position:absolute;right:12px;width:12px;height:12px;transform:rotate(90deg);color:var(--text2);pointer-events:none}
@media (hover:hover){.sel select:hover{background:var(--inset)}}
/* поиск */
.search{display:flex;align-items:center;gap:8px;height:44px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r-s);background:var(--tile);max-width:360px}
.search svg{width:16px;height:16px;color:var(--text2);flex:none}
.search input{border:0;background:var(--tile);color:var(--text);font-family:inherit;font-size:var(--fs-m);width:100%;outline:none}
.search input::placeholder{color:var(--text2);opacity:1}
.search:focus-within{outline:2px solid var(--action);outline-offset:2px}
/* глиф статуса темы */
svg.g{width:16px;height:16px;flex:none;color:var(--action)}
svg.g0{color:var(--line)}
.gl{display:flex;align-items:center;gap:8px}
/* неделя */
.wk{display:flex;gap:8px;padding:4px}
.wk span{width:var(--cell);height:var(--cell);border-radius:var(--r-s);background:var(--inset);color:var(--text2);font-size:var(--fs-s);line-height:var(--cell);text-align:center}
.wk .on{background:var(--action);color:var(--on-action)}
.wk .hoy{outline:2px solid var(--text);outline-offset:2px}
.wk .hoy:not(.on){background:var(--today);color:var(--on-today)}
/* полосы */
.bar{display:flex;gap:2px;height:8px;border-radius:var(--r-pill);background:var(--inset);overflow:hidden}
.bar i{display:block;height:100%;min-width:4px}
""" + _FLEX + """
.k1{background:var(--action)}.k2{background:var(--action-soft)}.k3{background:var(--hard)}
.seg{display:flex;gap:2px;height:8px}
.seg i{flex:1;border-radius:2px;background:var(--inset)}
.seg i.k1{background:var(--action)}.seg i.k2{background:var(--action-soft)}
/* начата: контур цвета «тренируем» */
.seg i.k4,.lg b.k4{background:var(--tile);border:2px solid var(--action-soft)}
.seg i.u{position:relative}
/* черта порога стоит в зазоре 2px между сегментами */
.seg i.u::after{content:"";position:absolute;right:-2px;top:-4px;bottom:-4px;width:2px;border-radius:2px;background:var(--text)}
.lg{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:var(--fs-s);line-height:20px;color:var(--text2)}
.lg span{display:inline-flex;align-items:center;gap:8px}
.lg b{width:8px;height:8px;border-radius:2px;display:inline-block;flex:none}
.lg b.k0{background:var(--inset);border:1px solid var(--line)}
.lg b.u{width:2px;height:12px;border-radius:2px;background:var(--text);margin:0 4px}
progress{appearance:none;-webkit-appearance:none;width:100%;height:8px;border:0;border-radius:var(--r-pill);background:var(--inset);overflow:hidden;display:block}
progress::-webkit-progress-bar{background:var(--inset)}
progress::-webkit-progress-value{background:var(--action);border-radius:var(--r-pill)}
progress::-moz-progress-bar{background:var(--action);border-radius:var(--r-pill)}
/* строки списка */
.list{list-style:none;margin:0;background:var(--tile);border-radius:var(--r-m);padding:4px 16px}
.list:empty{display:none}
.li{display:grid;grid-template-columns:16px minmax(0,1fr) auto;gap:12px;align-items:center;min-height:48px;padding:8px 0}
.li .t{min-width:0}
.li .ru{color:var(--text2);font-size:var(--fs-s);line-height:20px}
/* кнопки: главная одна на состояние */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:44px;padding:0 16px;border-radius:var(--r-s);border:1px solid var(--line);background:var(--tile);color:var(--text);font-family:inherit;font-size:var(--fs-m);line-height:24px;font-weight:400;cursor:pointer;transition:background-color var(--dur-2) var(--ease),transform var(--dur-1) var(--ease)}
.btn kbd{font-family:inherit;font-size:var(--fs-s);line-height:20px;color:var(--text2);border:0;background:none;padding:0}
.btn.prim{background:var(--action);border-color:var(--action);color:var(--on-action);font-weight:600}
.btn.prim kbd{color:var(--on-action);font-weight:400}
.btn:disabled{background:var(--inset);border-color:var(--inset);color:var(--text2);cursor:default}
.btn.s{height:36px;padding:0 12px;font-size:var(--fs-s)}
@media (hover:hover){.btn:not(:disabled):not(.prim):hover{background:var(--inset)}}
.btn:not(:disabled):active{transform:scale(0.97)}
.sin-teclas kbd{display:none}
@media (hover:none){.btn kbd{display:none}}
.fld{display:flex;flex-direction:column;gap:4px;min-width:0}
.chk{display:flex;align-items:center;gap:12px;min-height:44px;cursor:pointer}
.chk input{width:20px;height:20px;margin:0;accent-color:var(--action)}
#d-ficha .chk input{width:24px;height:24px}
/* раскрытие: цитата дня и настройки повтора */
.cita .q{font-size:var(--fs-l);line-height:28px;margin:8px 0 4px;max-width:640px}
.cita summary{cursor:pointer;color:var(--action);font-size:var(--fs-s);font-weight:600;list-style:none;display:inline-flex;align-items:center;gap:8px;min-height:32px;padding:0 8px 0 0;margin-top:8px}
.cita summary::-webkit-details-marker{display:none}
.cita summary svg{width:12px;height:12px;transition:transform var(--dur-2) var(--ease)}
.cita details[open] summary svg{transform:rotate(90deg)}
.cita details .cerrar,.cita details[open] .abrir{display:none}
.cita details[open] .cerrar{display:inline}
.cita details p{margin:4px 0 0}
/* Сегодня: полоса действия во всю ширину, ниже 2 x 2, внизу цитата */
.bento{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.c2{grid-column:span 2}.c4{grid-column:1/-1}
.lead{display:grid;grid-template-columns:fit-content(360px) minmax(0,1fr) fit-content(280px);gap:32px;align-items:center}
.lead .topic{margin-bottom:4px}
@media (max-width:1040px){.lead{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px 32px}.lsay{grid-column:1/-1;order:3}}
.foot{margin-top:auto;display:flex;flex-direction:column;gap:4px}
.led{margin:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px 24px}
.led dt,.led dd{margin:0}
.led dd{font-size:var(--fs-xl);line-height:32px;font-weight:600;display:flex;align-items:baseline;gap:8px}
/* Темы: уровень сверху, ниже все темы папками */
#p-temas h2,#p-errores .eh h2{font-size:var(--fs-l);line-height:28px}
.lvl{background:var(--tile);border-radius:var(--r-l);padding:24px;display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:32px 48px}
.lvl-main{display:flex;flex-direction:column;gap:16px;min-width:0}
.lvl-h{display:flex;flex-direction:column;gap:4px}
.lvl-n{display:flex;align-items:baseline;gap:8px}
.seg.wide{margin:4px 0}
.grupos{display:grid;grid-template-columns:max-content minmax(0,1fr) max-content;gap:8px 16px;align-items:center;margin-top:8px;font-size:var(--fs-s);line-height:20px}
.grupos .num{color:var(--text2)}
.facts{display:flex;flex-direction:column;min-width:0}
.fact{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:0 16px;align-items:baseline;padding:12px 0}
.fact:first-child{padding-top:0}
.fact dt{min-width:0}
.fact dd{margin:0;text-align:right}
.fact dd.num{font-size:var(--fs-l);line-height:28px;font-weight:600}
.facts .note{margin-top:auto;padding-top:24px}
.all{margin-top:48px}
.ctrl{margin-top:16px;display:flex;flex-wrap:wrap;gap:12px;align-items:center}
.ctrl .search{width:320px;max-width:100%}
#nada-t:not(:empty){margin-top:24px}
.lvs{margin-top:24px;display:flex;flex-direction:column;gap:12px}
.lvs+.say{margin-top:16px}
.lv{background:var(--tile);border-radius:var(--r-m);padding:0 16px}
.lv summary{display:grid;grid-template-columns:16px auto minmax(0,1fr);gap:8px;align-items:center;min-height:48px;cursor:pointer;list-style:none;border-radius:var(--r-m)}
.lv summary::-webkit-details-marker{display:none}
.lv .chev{width:12px;height:12px;color:var(--text2);justify-self:center;transition:transform var(--dur-2) var(--ease)}
.lv[open]>summary .chev{transform:rotate(90deg)}
@media (hover:hover){.lv summary:hover .chev{color:var(--text)}}
#p-temas .lvn{font-size:var(--fs-l);line-height:28px}
.lvt{font-size:var(--fs-s);line-height:20px;color:var(--text2);margin-left:8px;min-width:0}
.lv-b{padding:0 0 8px 24px}
.grp{padding-top:24px}
.grp h4{padding-bottom:8px}
.lv .li{grid-template-columns:16px minmax(0,1fr) 112px}
.li .st{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;min-width:0}
.mark{display:inline-flex;align-items:center;height:24px;padding:0 8px;border-radius:var(--r-s);background:var(--inset);color:var(--text);font-size:var(--fs-s);line-height:20px}
/* Ошибки */
.list+.say{margin-top:16px}
.down .eh{margin:0}
#p-errores .down .eh h2{font-size:var(--fs-m);line-height:24px}
.dn{display:flex;flex-wrap:wrap;gap:12px 48px}
.dn .n{display:flex;align-items:baseline;gap:8px;font-size:var(--fs-s);line-height:20px;color:var(--text2)}
.dn .n b{font-size:var(--fs-l);line-height:28px;color:var(--text);font-weight:600;font-variant-numeric:tabular-nums}
.up{padding-top:12px;font-size:var(--fs-s);line-height:20px;color:var(--text2)}
.up b{color:var(--text);font-weight:600;font-variant-numeric:tabular-nums}
.eh{display:flex;align-items:baseline;gap:12px;margin:48px 0 16px}
.eh:first-child{margin-top:0}
.ek{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr) 248px;gap:8px 24px;align-items:center;padding:16px 0}
.ek>div{min-width:0}
.ok{font-weight:600}
.mal{color:var(--text2)}
.cnt{display:grid;grid-template-columns:minmax(0,1fr) 32px;gap:4px 12px;align-items:center}
.cnt b{font-size:var(--fs-l);line-height:28px;font-weight:600;text-align:right;font-variant-numeric:tabular-nums}
.narrow{max-width:554px}
.li>b{font-weight:600;font-variant-numeric:tabular-nums}
.li .nog{grid-column:2}
/* Словарь */
.sum{background:var(--tile);border-radius:var(--r-l);padding:24px;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:24px 48px;align-items:end}
.sum-a{display:flex;flex-direction:column;gap:12px;min-width:0}
.tools{display:flex;flex-wrap:wrap;align-items:center;gap:12px 24px;margin:48px 0 16px}
.tools .search{flex:0 1 360px;min-width:0}
#lista .w{display:grid;grid-template-columns:200px minmax(0,1fr) minmax(0,200px);gap:4px 16px;align-items:baseline;min-height:48px;padding:12px 0}
.w .wd{font-size:var(--fs-l);line-height:28px;overflow-wrap:anywhere}
.w .ex{font-size:var(--fs-s);line-height:20px;color:var(--text2)}
.mk{display:flex;align-items:center;gap:8px}
.mk b{width:8px;height:8px;border-radius:2px;display:inline-block;flex:none}
.nada{margin:16px 0 0}
#d-filas .w{display:grid;grid-template-columns:minmax(0,220px) minmax(0,1fr) minmax(0,auto);gap:4px 16px;align-items:baseline;min-height:48px;padding:10px 0}
.w a{color:var(--text);text-decoration:none;font-size:var(--fs-l);line-height:28px;overflow-wrap:anywhere}
.w a:focus-visible{text-decoration:underline}
@media (hover:hover){.w a:hover{text-decoration:underline}}
.w .ru{color:var(--text2)}
#d-filas .st{color:var(--text2);font-size:var(--fs-s);line-height:20px;text-align:right}
.more{margin-top:16px}
#d-estado{margin-bottom:8px}
/* карточка слова */
.fh{margin:48px 0 0}
.fh h2{font-size:var(--fs-xl);line-height:32px;font-weight:600}
.fh h2:focus-visible{outline-offset:4px}
.fh .cap:empty,.er:empty{display:none}
.fb{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);gap:16px;margin-top:16px}
.dl{display:grid;grid-template-columns:minmax(0,170px) minmax(0,1fr);gap:12px 16px}
.dl dt{color:var(--text2);font-size:var(--fs-s);line-height:24px}
.rp{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:4px}
.rp li{display:grid;grid-template-columns:56px 56px minmax(0,1fr) auto;gap:4px 16px;align-items:baseline;min-height:36px;padding:6px 0}
.rp .cap{white-space:nowrap}
.edit{margin-top:16px}
.form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px 24px}
.fld.all2{grid-column:1/-1}
.inp{width:100%;height:44px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r-s);background:var(--tile);color:var(--text);font-family:inherit;font-size:var(--fs-m);line-height:24px}
textarea.inp{height:auto;padding:9px 12px;resize:vertical}
.inp::placeholder{color:var(--text2);opacity:1}
.inp[aria-invalid=true]{border:2px solid var(--hard)}
.fld .sel{display:flex}
.fld .sel select{width:100%}
.tg{display:flex;flex-wrap:wrap;gap:8px;min-height:36px}
.er{margin:16px 0 0;color:var(--text)}
.botones{display:flex;flex-wrap:wrap;gap:12px;margin-top:24px}
@media (max-width:900px){.fb{grid-template-columns:minmax(0,1fr)}}
@media (max-width:720px){#lista .w,#d-filas .w{grid-template-columns:minmax(0,1fr)}#d-filas .st{text-align:left}}
@media (max-width:640px){.form{grid-template-columns:minmax(0,1fr)}.dl{grid-template-columns:minmax(0,1fr);gap:0}.dl dd{margin-bottom:12px}.tools .search{flex-basis:100%}}
/* повтор карточек: экран без прокрутки, стол забирает высоту, что осталась после шапки и кнопок */
body:has(#tab-tarjetas:checked){height:100dvh;display:flex;flex-direction:column}
body:has(#tab-tarjetas:checked) .wrap{flex:1;min-height:0;width:100%;display:flex;flex-direction:column}
body:has(#tab-tarjetas:checked) main{flex:1;min-height:0;display:flex;flex-direction:column}
#tab-tarjetas:checked ~ main #p-tarjetas{display:flex;flex:1;min-height:0;flex-direction:column}
#repaso{flex:1;min-height:0;max-width:720px;width:100%;margin:0 auto;display:flex;flex-direction:column;gap:16px}
#repaso:focus{outline:none}
.set{display:none;position:relative;margin-left:auto}
#tab-tarjetas:checked ~ .tabrow .set{display:block}
.set.cita summary{margin-top:0;min-height:44px}
.pop{position:absolute;right:0;top:calc(100% + 8px);z-index:2;width:min(560px, calc(100vw - 32px));background:var(--tile);border:1px solid var(--line);border-radius:var(--r-m);padding:16px 24px 24px}
.sform{display:flex;flex-wrap:wrap;align-items:flex-end;gap:16px 24px}
.num80{width:96px;height:44px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r-s);background:var(--tile);color:var(--text);font-family:inherit;font-size:var(--fs-m)}
.pop .chk{margin-top:16px}
/* стол: колода слева, карта в центре, сброс справа; размер карты --cw от места на столе */
.stage{flex:1;min-height:200px;container-type:size;display:flex;justify-content:center;align-items:center;gap:32px;--cw:min(320px, calc(100cqh * 5 / 7), calc((100cqw - 64px) / 1.75))}
.side{display:flex;flex-direction:column;align-items:center;gap:12px}
.pile{position:relative;width:calc(var(--cw) * 0.375);height:calc(var(--cw) * 0.525)}
.pile>*{position:absolute;inset:0}
.pn{color:var(--text2)}
.slot{border:1.5px solid var(--line);border-radius:var(--r-m)}
/* карта: игральная, 5:7, рамка и угловые индексы */
.pc{display:block;border-radius:var(--r-m);background:var(--tile);padding:12px;container-type:inline-size}
.pc .in{height:100%;border:2px solid var(--inset);border-radius:var(--r-s);display:grid;grid-template-rows:auto 1fr auto;padding:12px 16px;min-width:0}
.idx{display:flex;flex-direction:column;align-items:flex-start;margin:0;font-size:var(--fs-s);line-height:20px;color:var(--text2)}
.idx .d{color:var(--action);font-weight:600}
.idx.bot{justify-self:end;transform:rotate(180deg)}
.mid{align-self:center;display:flex;flex-direction:column;gap:12px;text-align:center;min-width:0}
.word{margin:0;font-size:var(--fs-xxl);line-height:52px;font-weight:600;overflow-wrap:anywhere}
.word.long{font-size:var(--fs-xl);line-height:32px}
.pc .ex,.slot .ex{margin:0;font-size:var(--fs-m);line-height:24px;color:var(--text2)}
/* рубашка: синяя, буква ñ */
.rub,.b.rub{background:var(--action)}
.rub .in,.b.rub .in{border-color:var(--action-soft);display:flex;align-items:center;justify-content:center}
.enie{font-size:var(--fs-xxl);line-height:52px;color:var(--on-action)}
.b .rubi{display:none}
.b.rub .ans{display:none}
.b.rub .rubi{display:flex}
.b.rub .rubi .enie,.ghost .f.rub .enie{transform:scale(2.5)}
/* толщина колоды: края нижних карт видны снизу */
.deck .pc{padding:8px;border:2px solid var(--bg)}
.deck .pc .in{padding:0}
.deck .pc:nth-child(2){transform:translateY(12px)}
.deck .pc:nth-child(3){transform:translateY(8px)}
.deck .pc:nth-child(4){transform:translateY(4px)}
.pile>.mini{inset:auto;left:50%;top:50%;width:var(--cw);height:calc(var(--cw) * 1.4);transform:translate(-50%, -50%) scale(0.375)}
.disc:has(.mini:not([hidden])) .slot{visibility:hidden}
/* активная карта: наклон за курсором снаружи, переворот внутри */
.hand{position:relative;z-index:1;width:var(--cw);height:calc(var(--cw) * 1.4);perspective:1200px}
.tilt{position:relative;height:100%;transform-style:preserve-3d;transition:transform var(--dur-3) var(--ease)}
.tilt.sin{transition:none}
.flip{position:relative;width:100%;height:100%;transform-style:preserve-3d;transition:transform var(--dur-4) var(--ease)}
.flip.sin{transition:none}
.flip.open{transform:rotateY(180deg)}
.flip>.pc,.ghost>.pc{position:absolute;inset:0;backface-visibility:hidden;-webkit-backface-visibility:hidden}
.flip>.b,.ghost>.b{transform:rotateY(180deg)}
.ghost{position:absolute;inset:0;transform-style:preserve-3d;pointer-events:none}
.hand .slot{width:100%;height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;padding:24px;text-align:center}
.done{margin:0;font-size:var(--fs-l);line-height:28px;font-weight:600}
@container (max-width:240px){.word{font-size:var(--fs-xl);line-height:32px}.word.long{font-size:var(--fs-l);line-height:28px}.pc .ex{font-size:var(--fs-s);line-height:20px}}
/* действия под столом: наборы лежат в одной ячейке, высота постоянная */
.acts{display:grid}
.acts>.act,.acts>#r-estado{grid-area:1/1}
.acts>#r-estado{justify-self:center;align-self:end;text-align:center}
#r-acts[data-st=propuesta]>#r-estado,#r-acts[data-st=escribir]>#r-estado{align-self:start}
#r-acts[data-st=propuesta] .act,#r-acts[data-st=escribir]:has(#r-estado:not(:empty)) .act{padding-top:calc(var(--say, 24px) + 8px)}
.act{display:flex;flex-direction:column;gap:16px;align-items:center;align-self:start}
.act.off{visibility:hidden}
.act .fld{width:100%}
.field{display:flex;align-items:center;height:44px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r-s);background:var(--tile)}
.field input{border:0;background:var(--tile);color:var(--text);font-family:inherit;font-size:var(--fs-m);width:100%;outline:none}
.field:focus-within{outline:2px solid var(--action);outline-offset:2px}
.field input:read-only{color:var(--text2)}
.field .pre{color:var(--text2);font-size:var(--fs-m);margin-right:6px;white-space:nowrap}
.tl{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}
.tl.off{visibility:hidden}
.tl .btn{width:32px;height:32px;padding:0;font-size:var(--fs-m)}
.brow{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}
.grades{display:grid;grid-template-columns:repeat(4,minmax(0,1fr)) auto;gap:8px;width:100%}
.typ{display:grid;grid-template-columns:minmax(0,1fr) auto auto;align-items:end;gap:8px;width:100%}
/* низкий экран при повторе: шапка плотнее */
@media (max-height:820px){body:has(#tab-tarjetas:checked){padding-top:24px;padding-bottom:24px}body:has(#tab-tarjetas:checked) h1{font-size:var(--fs-xl);line-height:32px}body:has(#tab-tarjetas:checked) .tabrow{margin:16px 0}}
@media (max-width:719px){body{padding:16px}h1{font-size:var(--fs-xl);line-height:32px}.tabrow{margin:16px 0}.side{display:none}.stage{--cw:min(320px, calc(100cqh * 5 / 7), 100cqw)}.set{margin-left:0}.grades{grid-template-columns:repeat(4,minmax(0,1fr))}.grades .btn{padding:0 4px;font-size:var(--fs-s)}.grades .z{grid-column:1/-1;justify-self:center;padding:0 16px;font-size:var(--fs-m)}.typ{grid-template-columns:1fr 1fr}.typ .fld{grid-column:1/-1}.bento{grid-template-columns:minmax(0,1fr)}.c2{grid-column:auto}.lead,.lvl,.sum{grid-template-columns:minmax(0,1fr)}.ek{grid-template-columns:minmax(0,1fr)}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important}}
@media print{.tab-in,.tabrow,.tools,.ctrl,#p-tarjetas{display:none}main>.panel{display:block}}
/* режим высокой контрастности: заливки данных цветом текста, день с занятием - системным выделением */
@media (forced-colors:active){
.bar,.seg i,.lg b,.wk span,progress,.net,.tile,.pop,.pc,.slot,.list,.lvl,.sum,.lv{border:1px solid CanvasText}
.bar i,.seg i.k1,.seg i.k2,.lg b,.lg b.u,.seg i.u::after,.mk b{background:CanvasText}
.seg i.k4,.lg b.k4{background:Canvas;border:2px solid CanvasText}
.lg b.k0{background:Canvas}
.seg i.k2,.bar i.k2,.lg b.k2{background:Highlight}
.bar i.k3,.lg b.k3,.mk b{background:Canvas;border:2px dashed CanvasText}
.wk .on{background:Highlight;color:HighlightText}
progress::-webkit-progress-value{background:CanvasText}
progress::-moz-progress-bar{background:CanvasText}
.tabs label{border:1px solid ButtonText}
""" + _TAB_HC + """
svg.g,svg.g0{color:CanvasText}
.btn{border:1px solid ButtonText}.btn.prim{background:Highlight;color:HighlightText;border-color:Highlight}.btn.prim kbd{color:HighlightText}.btn:disabled{color:GrayText;border-color:GrayText}
.enie{color:CanvasText}
}"""
# единственный скрипт: вкладки, отметка дня, цитата, поиск. Данных ученика в нем нет: даты идут атрибутами data-d и data-hasta.
# norm совпадает с _q на Python: без ударений, U+0451 = е, знаки препинания - пробел. Блоки { } не пускают имена в panel.js
JS = """const norm = (t) => t.normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase()
  .replace(/[\\p{P}\\p{S}_]+/gu, " ").replace(/\\s+/g, " ").trim();
for (const r of document.querySelectorAll(".tab-in")) r.addEventListener("change", () => {
  try { history.replaceState(null, "", "#" + r.id); } catch (e) {}
});
function abrir() {
  const x = document.getElementById(location.hash.slice(1));
  if (x && x.classList.contains("tab-in")) x.checked = true;
}
abrir();
window.addEventListener("hashchange", abrir);
{
  // скрипт только отмечает и скрывает: сегодняшний день недели, строки дня сборки
  const d = new Date(), hoy = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  for (const c of document.querySelectorAll('[data-week] [data-d="' + hoy + '"]')) {
    c.classList.add("hoy");
    c.setAttribute("aria-current", "date");
    const w = c.parentElement;
    w.setAttribute("aria-label", w.getAttribute("aria-label") + ", сегодня " + c.textContent.toLowerCase());
  }
  for (const m of document.querySelectorAll("[data-hasta]")) if (hoy > m.dataset.hasta) m.hidden = true;
  // цитата дня: запись по номеру дня
  const cita = document.getElementById("cita");
  if (cita) {
    const c = CITAS[Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 864e5) % CITAS.length];
    cita.querySelector("[data-q-es]").textContent = c[0];
    cita.querySelector("[data-q-src]").textContent = c[1];
    cita.querySelector("[data-q-ru]").textContent = c[2];
    const an = cita.querySelector("[data-q-an]");
    an.textContent = c[3] ? "По-русски говорят: " + c[3] : "";
    an.hidden = !c[3];
  }
}
{
  // поиск и фильтры тем: скрывают строки, данные не считают
  const buscar = document.getElementById("buscar-t");
  if (buscar) {
    const lvs = [...document.querySelectorAll(".lv")], antes = lvs.map((x) => x.open), nada = document.getElementById("nada-t");
    const sels = [...document.querySelectorAll("select[data-ft]")];
    const filtrar = () => {
      const q = norm(buscar.value), F = Object.fromEntries(sels.map((x) => [x.dataset.ft, x.value]));
      const activo = q || F.estado || F.tipo || F.nivel;
      let vis = 0;
      lvs.forEach((lv, i) => {
        let n = 0;
        for (const r of lv.querySelectorAll(".li")) {
          const ok = (!q || r.dataset.q.includes(q)) && (!F.estado || r.dataset.estado === F.estado) && (!F.tipo || r.dataset.tipo === F.tipo);
          r.hidden = !ok;
          n += ok;
        }
        for (const g of lv.querySelectorAll(".grp")) g.hidden = !g.querySelector(".li:not([hidden])");
        lv.hidden = (F.nivel && lv.dataset.nivel !== F.nivel) || (activo && !n);
        lv.open = activo ? !lv.hidden : antes[i];
        vis += !lv.hidden;
      });
      nada.textContent = vis ? "" : "Таких тем нет";
    };
    buscar.addEventListener("input", filtrar);
    for (const x of sels) x.addEventListener("change", filtrar);
  }
}
{
  // словарь в файле: поиск без ударений, какие слова и тема слова
  const buscar = document.getElementById("buscar");
  if (buscar) {
    const filas = [...document.querySelectorAll("#lista .w")], nada = document.getElementById("nada");
    const sels = [...document.querySelectorAll("select[data-fp]")];
    for (const r of filas) r.dataset.q = norm(r.textContent + " " + r.dataset.tags);
    const filtrar = () => {
      const q = norm(buscar.value);
      let n = 0;
      for (const r of filas) {
        const ok = r.dataset.q.includes(q) && sels.every((x) => !x.value || r.dataset[x.dataset.fp] === x.value);
        r.hidden = !ok;
        n += ok;
      }
      nada.hidden = !!n;
    };
    buscar.addEventListener("input", filtrar);
    for (const x of sels) x.addEventListener("change", filtrar);
  }
}"""
JS = "const CITAS = " + json.dumps(CITAS, ensure_ascii=False) + ";\n" + JS


def _md(x) -> str:
    """Одна строка markdown: переводы строк и повторные пробелы схлопываются."""
    return " ".join(str(x).split())


def _campo(w) -> int | None:
    c = w.get("campo")
    return c if type(c) is int and c in lexico.CAMPOS else None


def _ejemplo(ej: str, p: dict) -> str:
    # у формы глагола в пропуске стоит сама форма, а не словарная форма в скобках
    return ej.replace("___", p["es"]) if p.get("forma") else textin.completar(ej, p["es"])


def _orden(d) -> list[dict]:
    return sorted(d.vocab["palabras"], key=lambda p: textin.dup_key(p["es"])[0])


def _mapa(state, cur) -> list[tuple[str, list[tuple[str, str]]]]:
    """Уровни и темы на них: (id, имя) в порядке справочника, личные в конце уровня."""
    out = []
    for lv in temas.LEVELS:
        rows = [(t.id, t.es) for t in curriculum.vivos(cur, lv)]
        rows += [(pid, p["es"]) for pid, p in state["personales"].items() if p.get("nivel") == lv]
        if rows:
            out.append((lv, rows))
    return out


def _tiempos(cur) -> list[tuple[str, str]]:
    return [(t.id, t.es) for lv in temas.LEVELS for t in curriculum.vivos(cur, lv, "tiempo")]


def _luego(state, cur) -> list[tuple[str, str]]:
    out = []
    for x in state["luego"]:
        tid = curriculum.resolve(cur, x["tema"])
        if tid:
            out.append((cur[tid].es, cur[tid].nivel))
    return out


def _errores(d) -> list[tuple[str, int]]:
    return sorted(((SUB_RU.get(s, s), n) for s, n in errores.por_subtipo(d).items()), key=lambda x: -x[1])


def progreso_md(ctx, d, cur, mapa=None) -> str:
    s, est = d.state, temas.estados(d.state, cur)
    p = s["perfil"]
    out = [WARNING, "", "# Прогресс"]
    if p.get("nombre"):
        out.append(f"Имя: {_md(p['nombre'])}")
    out.append(f"Уровень: {temas.nivel_texto(temas.nivel_info(s, cur, ctx.cfg, ctx.clock(), ctx.tz))} ({NOTA_NIVEL})")
    if p.get("objetivos"):
        out.append("Цели: " + ", ".join(OBJ_RU.get(o, _md(o)) for o in p["objetivos"]))

    def section(title, lines):
        out.extend(["", title, *(lines or ["пока пусто"])])

    lineas = []
    for lv, rows in mapa or _mapa(s, cur):
        lineas += [f"### {lv}", *(f"- {_md(nom)} - {ESTADO_RU[est[tid]]}" for tid, nom in rows)]
    section("## Карта тем", lineas)
    section("## Времена", [f"- {_md(nom)} - {ESTADO_RU[est[tid]]}" for tid, nom in _tiempos(cur)])
    section("## На потом", [f"- {_md(nom)} ({lv})" for nom, lv in _luego(s, cur)])
    section("## Частые ошибки", [f"- {sub}: {k}" for sub, k in _errores(d)])
    return "\n".join(out) + "\n"


def vocabulario_md(d, pal=None) -> str:
    out = [WARNING, "", "# Словарь"]
    for p in pal or _orden(d):
        out.append(f"- {_md(p['es'])} - {_md(', '.join(p['ru']))}")
        out += [f"  {_md(_ejemplo(e, p))}" for e in p.get("ejemplos", [])]
    if len(out) == 3:
        out.append("пока пусто")
    return "\n".join(out) + "\n"


def _dia(ctx, t) -> date:
    return dias.local_day(dias.parse_iso(t), ctx.tz, ctx.cfg.DAY_START_H)


def _desde(ctx, t, corte) -> bool:
    return _dia(ctx, t) > corte


def _q(s: str) -> str:
    """Ключ поиска как norm в JS: без ударений, U+0451 = е, знаки препинания и _ - пробел."""
    s = "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()
    return " ".join("".join(" " if c == "_" or unicodedata.category(c)[0] in "PS" else c for c in s).split())


def _plural(n: int, formas: tuple[str, str, str]) -> str:
    k = 2 if 11 <= n % 100 <= 14 else 0 if n % 10 == 1 else 1 if 2 <= n % 10 <= 4 else 2
    return f"{n} {formas[k]}"


def _dias_activos(ctx, d) -> set[date]:
    """Дни занятий: урок или слова, блок заданий, ошибки (у задания на слова темы нет), повтор слов в чате. Повторы в самом Anki не видны."""
    ts = [x["t"] for x in (*d.state["clases"], *d.errores)]
    ts += [r["t"] for e in d.state["temas"].values() for r in e.get("res") or []]
    # оценки и слова из упражнений; отмены, границы reinicio и погашенные оценки - не занятие
    ts += [r["t"] for r in memoria.vivas(d.vocab["repasos"], reinicio=False) if r.get("r") in memoria.RATING or r.get("src") == "ejercicio"]
    return {_dia(ctx, t) for t in ts}


def serie(activos: set[date], hoy: date) -> tuple[int, int]:
    """Дней подряд до сегодня (сегодня еще можно позаниматься, поэтому серия идет и со вчера) и рекорд."""
    x = hoy if hoy in activos else hoy - timedelta(days=1)
    n = 0
    while x in activos:
        n, x = n + 1, x - timedelta(days=1)
    record, run, prev = 0, 0, None
    for x in sorted(activos):
        run = run + 1 if prev and x - prev == timedelta(days=1) else 1
        record, prev = max(record, run), x
    return n, record


class _Vista:
    """Общее для вкладок панели: данные, статусы тем и экранирование."""

    def __init__(self, ctx, d, cur):
        self.ctx, self.d, self.cur, self.cfg = ctx, d, cur, ctx.cfg
        self.s, self.p = d.state, d.state["perfil"]
        self.est = temas.estados(d.state, cur)
        self.hoy = dias.today(ctx)
        self.vy = self.p.get("trato") == "vy"

    def nombre(self, tid):
        return self.cur[tid].es if tid in self.cur else self.s["personales"][tid]["es"]

    def ru(self, tid):
        return self.cur[tid].ru if tid in self.cur else (self.s["personales"][tid].get("ru") or "")

    def existe(self, tid):
        return tid in self.cur or tid in self.s["personales"]

    @staticmethod
    def es(x):   # WCAG 3.1.2: экранный диктор читает испанское по-испански; внутри русской строки - гротеском
        return f'<span lang="es">{html.escape(x)}</span>'

    def di(self, frase: str, es: str = "", cls: str = "say") -> str:
        """Одна подсказка репетитору на экран; испанское внутри фразы - в lang="es"."""
        return (f'<p class="{cls}">{"Скажите" if self.vy else "Скажи"} репетитору: '
                f'«{html.escape(frase)}{self.es(es) if es else ""}»</p>')

    def semana(self, t: str, atras: int = 0) -> bool:
        """День t в неделе, которая кончается в день сборки (atras=1 - в предыдущей)."""
        fin = self.hoy - timedelta(days=7 * atras)
        return fin - timedelta(days=6) <= _dia(self.ctx, t) <= fin


def _corta(x: date) -> str:
    return f"{x.day} {MES_CORTO[x.month - 1]}"


def _rango(a: date, b: date) -> str:
    return f"{a.day}-{b.day} {MES_CORTO[b.month - 1]}" if (a.year, a.month) == (b.year, b.month) else f"{_corta(a)} - {_corta(b)}"


def _n(x: int) -> str:
    return f"{x:,}".replace(",", " ")   # тысячи - узким неразрывным пробелом: 1 247


def _y(partes: list[str]) -> str:
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " и " + partes[-1]


def _glifo(estado: str, con_nombre: bool = False) -> str:
    """Круг статуса темы; слово статуса - рядом (aria-hidden) или в aria-label."""
    a = f'role="img" aria-label="{ESTADO_RU[estado]}"' if con_nombre else 'aria-hidden="true"'
    g = GLIFO[estado]
    return f'<svg class="g g{g}" {a} focusable="false"><use href="#g{g}"/></svg>'


def _chev() -> str:
    return '<svg aria-hidden="true" focusable="false"><use href="#i-chev"/></svg>'


def _leyenda(partes) -> str:
    """Легенда «Слово число»: только непустые части."""
    return ('<div class="lg num">' + "".join(f'<span><b class="{k}"></b>{t} {_n(n)}</span>' for k, t, n in partes if n)
            + "</div>")


def _paso_a_dominado(v: _Vista, e: dict) -> str | None:
    """Момент последнего перехода темы в «уверенно»: история результатов проигрывается заново."""
    estado, cuando = None, None
    for i, r in enumerate(e.get("res") or []):
        nuevo = temas.recompute({**e, "res": e["res"][:i + 1], "estado": estado}, v.cfg, v.ctx.tz)
        if nuevo == "dominado" and estado != "dominado":
            cuando = r["t"]
        estado = nuevo
    return cuando


def _en_practica(v: _Vista) -> list[str]:
    """Темы в практике, затем отложенные «на потом», которые уже в зоне ученика."""
    out = [tid for tid, x in v.est.items() if x == "practicando" and v.existe(tid)]
    for x in v.s["luego"]:
        tid = curriculum.resolve(v.cur, x["tema"])
        if tid and tid not in out and temas.zona(v.s, v.cur, tid, v.p.get("nivel"))[0]:
            out.append(tid)
    return out


def _lead(v: _Vista) -> list[str]:
    """Полоса действия: тема, что это, после какой темы, подсказка репетитору, две следующие."""
    e = html.escape
    lista = _en_practica(v)
    if not lista:
        return ['<section class="tile c4" id="ahora"><p>Тем в практике пока нет</p></section>']
    t0 = lista[0]
    info = [f'<h2 class="topic es" lang="es" id="t-lead">{e(v.nombre(t0))}</h2>']
    if v.ru(t0):
        info.append(f'<p class="cap">{e(v.ru(t0))}</p>')
    antes = [r for r in (curriculum.canonical(v.cur, x) for x in (v.cur[t0].requiere if t0 in v.cur else ())) if r in v.cur]
    if antes:
        info.append(f'<p class="cap">после {v.es(v.cur[antes[-1]].es)}</p>')
    out = ['<section class="tile c4 lead" id="ahora" aria-labelledby="t-lead">', "<div>", *info, "</div>",
           v.di("дай упражнения на ", v.nombre(t0), "say lsay")]
    if lista[1:]:
        out += ["<div>", '<p class="cap">Затем</p>',
                *(f'<div class="gl">{_glifo(v.est[t], True)}<span class="es" lang="es">{e(v.nombre(t))}</span></div>'
                  for t in lista[1:3]), "</div>"]
    return out + ["</section>"]


def _hoy_partes(v: _Vista) -> list[str]:
    """Что сделано в день сборки: уроки, блоки, тексты, повторения слов."""
    hoy = lambda t: _dia(v.ctx, t) == v.hoy
    lecciones = sum(1 for c in v.s["clases"] if c.get("temas") and hoy(c["t"]))
    bloques = textos = 0
    for tid, e in v.s["temas"].items():
        k = sum(1 for r in e.get("res") or [] if not r.get("pl") and hoy(r["t"]))
        if tid in v.cur and v.cur[tid].tipo == "lectura":
            textos += k
        else:
            bloques += k
    palabras = sum(1 for r in memoria.vivas(v.d.vocab["repasos"], reinicio=False) if r.get("r") in memoria.RATING and hoy(r["t"]))
    formas = (("урок", "урока", "уроков"), ("блок", "блока", "блоков"), ("текст", "текста", "текстов"), ("слово", "слова", "слов"))
    return [_plural(n, f) for n, f in zip((lecciones, bloques, textos, palabras), formas) if n]


def _t_clases(v: _Vista, activos: set[date]) -> list[str]:
    """Занятия: полоса последних 7 дней, итог дня сборки, серия, тема, ставшая уверенной."""
    hoy = v.hoy
    semana = [hoy - timedelta(days=k) for k in range(6, -1, -1)]
    on = [x for x in semana if x in activos]
    aria = "Занятия " + ", ".join(f"{DIAS_SEM[x.weekday()].lower()} {x.day}" for x in on) if on else "Занятий не было"
    marca = ' class="on"'
    celdas = "".join(f'<span{marca if x in activos else ""} data-d="{x.isoformat()}">{DIAS_SEM[x.weekday()]}</span>' for x in semana)
    pie = []
    if hoy in activos:
        partes = _hoy_partes(v)
        pie.append(f'<p class="num" data-hasta="{hoy}">Сегодня {_y(partes) if partes else "есть занятие"}</p>')
    elif activos:
        pie.append(f"<p>Последнее занятие {_corta(max(activos))}</p>")
    else:
        pie.append("<p>Занятий пока не было</p>")
    n, record = serie(activos, hoy)
    if n >= 2:   # серия только пока идет; о прерванной ничего (решение владельца 2026-12-13)
        pie.append(f'<p class="cap num" data-hasta="{hoy}">Подряд {_plural(n, DIAS)}'
                   + (f", рекорд {record}" if record > n else "") + "</p>")
    hechas = [(t, tid) for tid, e in v.s["temas"].items()
              if v.est.get(tid) == "dominado" and v.existe(tid) and (t := _paso_a_dominado(v, e)) and v.semana(t)]
    if hechas:   # факт без похвалы: «ser y estar теперь уверенно», виден неделю
        t, tid = max(hechas)
        pie.append(f'<p class="cap" data-hasta="{_dia(v.ctx, t) + timedelta(days=6)}">{v.es(v.nombre(tid))} теперь уверенно</p>')
    return ['<section class="tile c2" id="hoy">', "<h2>Занятия</h2>",
            f'<div><p class="cap">{_rango(semana[0], hoy)}</p>',
            f'<div class="wk" data-week role="img" aria-label="{aria}">{celdas}</div></div>',
            '<div class="foot">', *pie, "</div>", "</section>"]


def _t_temas(v: _Vista) -> list[str]:
    """Темы уровня: по сегменту на тему, в работе - начатые и тренируемые."""
    nivel = v.p.get("nivel")
    if not nivel:
        return ['<section class="tile c2" id="nivel-hoy"><h2>Темы</h2><p>Уровень не задан</p></section>']
    ids = [t.id for t in curriculum.vivos(v.cur, nivel)]   # как nivel_info: без личных тем
    cnt = Counter(v.est.get(t, "nuevo") for t in ids)
    dom, obra = cnt["dominado"], cnt["practicando"] + cnt["visto"]
    resto = len(ids) - dom - obra
    segs = '<i class="k1"></i>' * dom + '<i class="k2"></i>' * obra + "<i></i>" * resto
    return ['<section class="tile c2" id="nivel-hoy">', f"<h2>Темы {nivel}</h2>", f'<div class="big num">{dom} из {len(ids)}</div>',
            f'<div class="seg" role="img" aria-label="Темы {nivel}: уверенно {dom}, в работе {obra}, не начаты {resto}">{segs}</div>',
            _leyenda((("k1", "Уверенно", dom), ("k2", "В работе", obra), ("k0", "Не начаты", resto))), "</section>"]


def _palabras_datos(v: _Vista, pal) -> tuple[set, int, int, int]:
    """Трудные (id), новые, в повторении, трудные среди повторяемых: три непересекающиеся группы."""
    dif = {w["id"] for w in lexico.dificiles(v.d, v.cfg.LAPSOS_DIFICIL)}
    nuevas = sum(1 for w in pal if memoria.nueva(w))
    duras = sum(1 for w in pal if not memoria.nueva(w) and w["id"] in dif)
    return dif, nuevas, len(pal) - nuevas - duras, duras


def _palabras_num(v: _Vista, pal) -> list[str]:
    """Число слов и составная полоса; в режиме Anki полоса пустая, слова ведет Anki."""
    out = [f'<div class="huge num">{_n(len(pal))}</div>']
    if store.is_anki(v.p):
        return out + ['<div class="bar"></div>', '<p class="cap">Слова ведет Anki</p>']
    _dif, nuevas, rep, duras = _palabras_datos(v, pal)
    partes = (("k1", "В повторении", rep), ("k2", "Новые", nuevas), ("k3", "Трудные", duras))
    segs = "".join(f'<i class="{k} f{max(1, round(100 * n / len(pal)))}"></i>' for k, _, n in partes if n)
    return out + [f'<div class="bar" role="img" aria-label="Слова: новые {nuevas}, в повторении {rep}, трудные {duras}">{segs}</div>',
                  _leyenda(partes)]


def _t_palabras(v: _Vista, pal) -> list[str]:
    cuerpo = _palabras_num(v, pal) if pal else ["<p>Пока нет слов</p>"]
    return ['<section class="tile c2" id="palabras-hoy">', "<h2>Слова</h2>", *cuerpo, "</section>"]


def _t_14(v: _Vista) -> list[str]:
    """Четыре числа за ERRORS_DAYS дней: уроки, блоки, тексты, повторения слов."""
    ctx, ndias = v.ctx, v.cfg.ERRORS_DAYS
    corte = v.hoy - timedelta(days=ndias)
    lecciones = sum(1 for c in v.s["clases"] if c.get("temas") and _desde(ctx, c["t"], corte))   # «запиши слово» - не урок
    # блок упражнений и вопросы к тексту - один resultado; задания лесенки (pl) - проверка уровня, не практика
    res = {False: [], True: []}
    for tid, e in v.s["temas"].items():
        res[tid in v.cur and v.cur[tid].tipo == "lectura"] += [r for r in e.get("res") or [] if not r.get("pl") and _desde(ctx, r["t"], corte)]
    repasos = sum(1 for r in memoria.vivas(v.d.vocab["repasos"], reinicio=False)
                  if r.get("r") in memoria.RATING and _desde(ctx, r["t"], corte))   # без упражнений и отмен
    out = ['<section class="tile c2" id="clases">', f"<h2>{_plural(ndias, DIAS)}</h2>"]
    if not (lecciones or res[False] or res[True] or repasos):
        return out + ["<p>Занятий за эти дни нет</p>", "</section>"]

    def dato(nombre, n, extra=""):
        return f"<div><dt>{nombre}</dt><dd>{_n(n)}{extra}</dd></div>"

    def zach(rs):
        return f' <span class="cap">зачтено {sum(r["r"] == "ok" for r in rs)}</span>' if rs else ""
    return out + ['<dl class="led num">', dato("Уроки", lecciones), dato("Блоки упражнений", len(res[False]), zach(res[False])),
                  dato("Тексты", len(res[True]), zach(res[True])), dato("Повторения слов", repasos), "</dl>", "</section>"]


def _t_cita(v: _Vista) -> list[str]:
    """Цитата дня: без скрипта видна цитата дня сборки, скрипт ставит цитату дня открытия."""
    e = html.escape
    es, fuente, ru, analogo = CITAS[(v.hoy - date(1970, 1, 1)).days % len(CITAS)]
    an = f'<p class="cap" data-q-an>По-русски говорят: {e(analogo)}</p>' if analogo else '<p class="cap" data-q-an hidden></p>'
    return ['<section class="tile cita c4" id="cita" aria-labelledby="t-cita">', '<h2 class="cap" id="t-cita">Цитата дня</h2>',
            f'<p class="q es" lang="es" data-q-es>{e(es)}</p>', f'<p class="cap" data-q-src>{e(fuente)}</p>',
            f'<details><summary>{_chev()}<span class="abrir">Показать перевод</span><span class="cerrar">Скрыть</span></summary>'
            f"<p data-q-ru>{e(ru)}</p>{an}</details>", "</section>"]


def _tab_hoy(v: _Vista, pal) -> list[str]:
    return ['<div class="bento">', *_lead(v), *_t_clases(v, _dias_activos(v.ctx, v.d)), *_t_temas(v), *_t_palabras(v, pal),
            *_t_14(v), *_t_cita(v), "</div>"]


def _nivel(v: _Vista) -> list[str]:
    """Уровень: сегменты тем с порогом, группы, дни на уровне и переходная проверка (5.3)."""
    cfg = v.cfg
    info = temas.nivel_info(v.s, v.cur, cfg, v.ctx.clock(), v.ctx.tz)
    nivel = info["nivel"]
    nota = f'<p class="cap note">{NOTA_NIVEL[0].upper() + NOTA_NIVEL[1:]}</p>'
    if not nivel:
        return ['<section class="lvl" id="nivel" aria-labelledby="lvl-h"><div class="lvl-main">',
                '<h2 id="lvl-h">Уровень не задан</h2>', "</div>", f'<div class="facts">{nota}</div>', "</section>"]
    ids = [t.id for t in curriculum.vivos(v.cur, nivel)]
    cnt = Counter(v.est.get(t, "nuevo") for t in ids)
    orden = (("dominado", "k1"), ("practicando", "k2"), ("visto", "k4"), ("nuevo", "k0"))
    umbral = info["umbral"]
    clases = [k for est, k in orden for _ in range(cnt[est])]
    segs = "".join("<i" + (f' class="{c}"' if (c := " ".join(x for x in (k if k != "k0" else "", "u" if umbral and i == umbral - 1 else "") if x)) else "")
                   + "></i>" for i, k in enumerate(clases))
    aria = f"Темы {nivel}: " + ", ".join(f"{ESTADO_RU[est]} {cnt[est]}" for est, _ in orden) + (f"; порог перехода около {umbral}" if umbral else "")
    ley = _leyenda([(k, ESTADO_RU[est].capitalize(), cnt[est]) for est, k in orden])
    if umbral:
        ley = ley[:-6] + f'<span><b class="u"></b>Порог около {umbral}</span></div>'
    main = ['<section class="lvl" id="nivel" aria-labelledby="lvl-h">', '<div class="lvl-main">', '<div class="lvl-h">',
            f'<h2 id="lvl-h">Уровень {nivel}</h2>']
    if info["pct"] is None:
        main.append(f'<p class="cap">Счет появится, когда будет проверено {cfg.LEVEL_MIN_CHECKED} тем уровня,'
                    f' сейчас проверено {info["checked"]}</p>')
    else:
        main.append(f'<p class="lvl-n"><span class="big num">{info["dom"]} из {info["total"]}</span><span>уверенно</span></p>')
    main += ["</div>", f'<div class="seg wide" role="img" aria-label="{aria}">{segs}</div>', ley]
    hechos = []
    if info["pct"] is not None:
        grupos = []
        for nombre_g, tipos in GRUPOS.items():
            g = [t.id for t in curriculum.vivos(v.cur, nivel) if t.tipo in tipos]
            if g:
                k = sum(v.est[t] == "dominado" for t in g)
                grupos.append(f'<span>{nombre_g.capitalize()}</span><progress max="{len(g)}" value="{k}" aria-hidden="true">{k}</progress>'
                              f'<span class="num">{k} из {len(g)}</span>')
        if grupos:
            main.append('<div class="grupos">' + "".join(grupos) + "</div>")
        if info["dias_min"]:
            pt = temas.prueba_texto(info)
            hechos = [("Дней с занятиями на уровне", f'<dd class="num">{info["dias"]}</dd>'),
                      ("Условие перехода", f"<dd>{_plural(info['dias_min'], DIAS)}</dd>"),
                      ("Переходная проверка", f'<dd>{html.escape({"si": "можно пройти", "no": "пока рано"}.get(pt, pt))}</dd>')]
        if info["sobre_umbral"]:
            sig = temas.LEVELS[temas.LEVELS.index(nivel) + 1]
            main.append(f'<p>Можно переходить на {sig}: {"скажите" if v.vy else "скажи"} об этом в чате</p>')
    facts = ['<div class="facts">']
    if hechos:
        facts += ["<dl>", *(f'<div class="fact"><dt>{k}</dt>{dd}</div>' for k, dd in hechos), "</dl>"]
    return main + ["</div>", *facts, nota, "</div>", "</section>"]


def _mapa_html(v: _Vista, mapa) -> list[str]:
    """Папки: уровень, внутри вид темы. Открыт уровень ученика; начатые выше."""
    e = html.escape
    luego = {curriculum.resolve(v.cur, x["tema"]) for x in v.s["luego"]}
    orden = {"practicando": 0, "visto": 1, "nuevo": 2, "dominado": 3}
    propio = v.p.get("nivel") or "A1"
    tipo_de = lambda tid: v.cur[tid].tipo if tid in v.cur else "propia"
    todos = [(lv, tid) for lv, rows in mapa for tid, _ in rows]
    por_est, por_tipo = Counter(v.est[t] for _, t in todos), Counter(tipo_de(t) for _, t in todos)
    tipos = [*(t for t in TIPO_RU if t in por_tipo), *sorted(set(por_tipo) - set(TIPO_RU))]
    cuerpo = []
    for lv, rows in mapa:
        cnt = Counter(v.est[tid] for tid, _ in rows)
        resumen = ", ".join(f"{ESTADO_RU[k]} {cnt[k]}" for k in reversed(temas.ESTADOS) if cnt[k])
        cuerpo += [f'<details class="lv" data-nivel="{lv}"{" open" if lv == propio else ""}>',
                   f'<summary><svg class="chev" aria-hidden="true" focusable="false"><use href="#i-chev"/></svg>'
                   f'<h3 class="lvn">{lv}</h3><span class="lvt">{resumen}</span></summary>', '<div class="lv-b">']
        grupos = {}
        for tid, nom in rows:
            grupos.setdefault(tipo_de(tid), []).append((tid, nom))
        for tipo in [t for t in tipos if t in grupos]:
            cuerpo += [f'<div class="grp" data-tipo="{e(tipo)}">', f"<h4>{e(TIPO_RU.get(tipo, tipo).capitalize())}</h4>"]
            for tid, nom in sorted(grupos[tipo], key=lambda x: orden[v.est[x[0]]]):   # sorted устойчив: порядок справочника внутри статуса
                x = v.cur.get(tid)
                q = _q(" ".join([tid, nom, v.ru(tid), *(x.alias if x else ())]))
                ru = f' <span class="ru">{e(v.ru(tid))}</span>' if v.ru(tid) else ""
                marca = ' <span class="mark">на потом</span>' if tid in luego else ""
                cuerpo.append(f'<div class="li" data-estado="{v.est[tid]}" data-tipo="{e(tipo)}" data-q="{e(q)}">{_glifo(v.est[tid])}'
                              f'<div class="t"><span class="es" lang="es">{e(nom)}</span>{ru}</div>'
                              f'<span class="st"><span class="cap">{ESTADO_RU[v.est[tid]]}</span>{marca}</span></div>')
            cuerpo.append("</div>")
        cuerpo += ["</div>", "</details>"]

    def sel(f, rotulo, todos_, opciones):
        return (f'<label class="sel"><select data-ft="{f}" aria-label="{rotulo}"><option value="">{todos_}</option>'
                + "".join(f'<option value="{e(k)}">{e(t)} {n}</option>' for k, t, n in opciones) + f"</select>{_chev()}</label>")
    ejemplo = next((nom for est in ("practicando", "visto", "nuevo") for tid, nom in next((r for lv, r in mapa if lv == propio), [])
                    if v.est[tid] == est), "presente")   # подсказка - тема, которую ученик сейчас проходит
    return ['<section class="all" id="mapa" aria-labelledby="all-h">', '<h2 id="all-h">Темы по уровням</h2>', '<div class="ctrl">',
            '<label class="search"><svg aria-hidden="true" focusable="false"><use href="#i-search"/></svg><input type="search" id="buscar-t"'
            ' placeholder="Тема" aria-label="Поиск по темам" autocomplete="off"></label>',
            sel("nivel", "Уровень", "Все уровни", [(lv, lv, len(rows)) for lv, rows in mapa]),
            sel("estado", "Статус", "Все статусы", [(k, ESTADO_RU[k].capitalize(), por_est[k]) for k in reversed(temas.ESTADOS) if por_est[k]]),
            sel("tipo", "Вид темы", "Все виды", [(t, TIPO_RU.get(t, t).capitalize(), por_tipo[t]) for t in tipos]), "</div>",
            '<noscript><p class="cap">Поиск и фильтры работают только при включенном JavaScript</p></noscript>',
            '<p id="nada-t" class="cap" role="status"></p>', '<div class="lvs">', *cuerpo, "</div>",
            v.di("объясни ", ejemplo), "</section>"]


def _tab_temas(v: _Vista, mapa) -> list[str]:
    return [*_nivel(v), *_mapa_html(v, mapa)]


def _tab_errores(v: _Vista) -> list[str]:
    e, hoy, ndias = html.escape, v.hoy, v.cfg.ERRORS_DAYS
    corte = hoy - timedelta(days=ndias)
    recientes = [x for x in v.d.errores if _desde(v.ctx, x["t"], corte)]
    rango = _rango(hoy - timedelta(days=ndias - 1), hoy)
    if not recientes:
        return ['<section id="errores">', f"<p>Ошибок за {rango} не записано</p>", "</section>"]
    sub = lambda s: e(SUB_RU.get(s, s))
    out = ['<section id="errores">']
    ahora = Counter(x["sub"] for x in recientes if v.semana(x["t"]))
    antes = Counter(x["sub"] for x in recientes if v.semana(x["t"], 1))
    menos = sorted((s for s in antes if ahora[s] < antes[s]), key=lambda s: ahora[s] - antes[s])
    mas = sorted((s for s in ahora if antes[s] and ahora[s] > antes[s]), key=lambda s: antes[s] - ahora[s])
    if menos:
        semanas = f"{_rango(hoy - timedelta(days=6), hoy)}, было {_rango(hoy - timedelta(days=13), hoy - timedelta(days=7))}"
        out += ['<div class="tile down">', f'<div class="eh"><h2>Стало меньше</h2><span class="cap">{semanas}</span></div>',
                '<div class="dn">', *(f'<div><div>{sub(s)}</div><div class="n"><span class="sr">стало</span><b>{ahora[s]}</b>было {antes[s]}</div></div>'
                                      for s in menos), "</div>"]
        if mas:
            out.append('<p class="up">Стало больше: ' + ", ".join(f"{sub(s)} <b>{ahora[s]}</b>, было {antes[s]}" for s in mas) + "</p>")
        out.append("</div>")
    subs = Counter(x["sub"] for x in recientes).most_common()
    total = sum(k for _, k in subs)
    out += [f'<div class="eh"><h2>По видам</h2><span class="cap">{rango}</span></div>', '<ul class="list" role="list">']
    for s, k in subs:
        que, bien, mal = SUB_INFO.get(s, ("", "", ""))
        nombre = SUB_RU.get(s, s)
        ej = f'<span class="ok" lang="es">{e(bien)}</span>, <span class="mal">а не {v.es(mal)}</span>' if bien else ""
        out.append(f'<li class="ek"><div><h3>{e(nombre[0].upper() + nombre[1:])}</h3>' + (f'<div class="cap">{e(que)}</div>' if que else "")
                   + f'</div><div>{ej}</div><div class="cnt"><progress max="{total}" value="{k}" aria-hidden="true">{k}</progress>'
                   f"<b>{k}</b></div></li>")
    out += ["</ul>", v.di(f"дай упражнения на {SUB_EN.get(subs[0][0], subs[0][0])}")]
    por_tema = {}
    for x in recientes:
        if x.get("tema"):
            por_tema.setdefault(curriculum.canonical(v.cur, x["tema"]), Counter())[x["sub"]] += 1
    top = sorted(((t, c) for t, c in por_tema.items() if v.existe(t)), key=lambda x: -sum(x[1].values()))[:5]
    sin = sum(1 for x in recientes if not x.get("tema"))
    if top or sin:
        out += ['<div class="eh"><h2>Темы, где их больше</h2></div>', '<ul class="list narrow" role="list">',
                *(f'<li class="li">{_glifo(v.est.get(t, "nuevo"), True)}<div><div class="es" lang="es">{e(v.nombre(t))}</div>'
                  f'<div class="cap">{e(", ".join(f"{SUB_RU.get(s, s)} {k}" for s, k in c.most_common()))}</div></div>'
                  f"<b>{sum(c.values())}</b></li>" for t, c in top)]
        if sin:
            out.append(f'<li class="li"><div class="nog">Без темы</div><b>{sin}</b></li>')
        out.append("</ul>")
    return out + ["</section>"]


RESPUESTA_RU = {"auto": "кнопки на ES-RU, ввод на RU-ES", "botones": "только кнопки", "escribir": "ввод ответа"}
RAPIDOS = (("es:debil", "слабые"), ("es:sanguijuela", "пиявки"), ("es:nueva", "новые"), ("es:hoy", "к повтору сегодня"),
           ("es:pausa", "на паузе"))


def _ajustes(v: _Vista) -> str:
    """Настройки повтора: ссылка справа в ряду вкладок, видна на вкладке повтора, раскрывается плашкой поверх стола."""
    modo = v.p.get("respuesta") or "auto"
    minutos = v.p.get("minutos_dia") or store.PERFIL["minutos_dia"]
    return ('<div class="set cita"><details>' f"<summary>{_chev()}Настройки повтора</summary>"
            '<div class="pop"><div class="sform">'
            '<label class="fld"><span class="cap">Ответ</span><span class="sel"><select id="aj-respuesta">'
            + "".join(f'<option value="{k}"{" selected" if k == modo else ""}>{t}</option>' for k, t in RESPUESTA_RU.items())
            + f"</select>{_chev()}</span></label>"
            f'<label class="fld"><span class="cap">Минут в день</span><input class="num80 num" type="number" id="aj-minutos"'
            f' min="5" max="120" step="1" value="{int(minutos)}"></label>'
            '<button type="button" class="btn" id="aj-guardar">Сохранить</button></div>'
            '<label class="chk"><input type="checkbox" id="aj-teclas" checked> Быстрые клавиши: пробел, 1-4, Z</label>'
            '<p class="cap" id="aj-estado" role="status"></p></div></details></div>')


def _tab_tarjetas(v: _Vista) -> list[str]:
    """Повтор в панели сервера: стол с колодой; карты, кнопки и движение рисует panel.js по /api/cola."""
    if store.is_anki(v.p):
        return ['<section id="tarjetas">', "<p>В режиме Anki слова повторяются в Anki</p>", "</section>"]
    rub = '<span class="pc rub"><span class="in"></span></span>'
    return ['<section id="repaso" tabindex="-1" aria-labelledby="h-repaso">', '<h2 class="sr" id="h-repaso">Повтор карточек</h2>', '<div class="stage">',
            '<div class="side"><div class="pile deck" id="r-deck" aria-hidden="true"><span class="slot"></span>' + rub * 3
            + '<span class="pc rub"><span class="in"><span class="enie es">ñ</span></span></span></div>'
            '<p class="cap pn num" id="r-deck-n" aria-hidden="true"></p></div>',
            '<div class="hand"><div class="tilt" id="r-tilt" hidden><div class="flip" id="r-flip"><div class="pc f" id="r-fq"></div>'
            '<div class="pc b" id="r-fa" aria-hidden="true"><div class="in ans"></div><div class="in rubi"><span class="enie es">ñ</span></div>'
            "</div></div></div>"
            '<div class="slot" id="r-slot"><p class="done" id="r-cuenta" role="status">Карточки загружаются</p><p class="ex" id="r-hint"></p></div></div>',
            '<div class="side"><div class="pile disc" id="r-disc" aria-hidden="true"><span class="slot"></span>'
            '<div class="pc f mini" id="r-top" hidden></div></div><p class="cap pn num" id="r-disc-n" aria-hidden="true"></p></div>',
            "</div>", '<div class="acts" id="r-acts"><p class="cap" id="r-estado" role="status" aria-live="polite"></p></div>',
            "</section>", '<noscript><p>Карточки работают только при включенном JavaScript</p></noscript>']


def _palabras_servido() -> list[str]:
    """Словарь в панели сервера: поиск и карточка слова через API, список рисует panel.js."""
    return ['<div id="d-lista">', '<div class="tools">',
            '<label class="search"><svg aria-hidden="true" focusable="false"><use href="#i-search"/></svg><input type="search" id="d-q"'
            ' placeholder="Найти слово, перевод или пример" aria-label="Поиск по словарю" autocomplete="off" spellcheck="false"></label>',
            '<label class="sel"><select id="d-f" aria-label="Какие слова"><option value="">Все слова</option>'
            + "".join(f'<option value="{f}">{t}</option>' for f, t in RAPIDOS) + f"</select>{_chev()}</label>", "</div>",
            '<p class="cap" id="d-estado" role="status"></p>', '<ul class="list" role="list" id="d-filas" aria-label="Список слов"></ul>',
            '<div class="more"><button type="button" class="btn prim" id="d-mas" hidden>Показать еще</button></div>', "</div>",
            '<div id="d-ficha" hidden></div>',
            '<noscript><p>Поиск по словарю работает только при включенном JavaScript</p></noscript>']


def _tab_palabras(v: _Vista, pal, servido: bool = False) -> list[str]:
    e = html.escape
    dif = _palabras_datos(v, pal)[0]
    out = ['<section class="sum" id="palabras" aria-labelledby="h-pal">', '<div class="sum-a">', '<h2 id="h-pal">Словарь</h2>']
    if not pal:
        return out + ["<p>Слов пока нет: они появятся после уроков или по просьбе «запиши слово»</p>", "</div>", "</section>"]
    out += _palabras_num(v, pal)
    if servido:   # числа статичны: после ответов в сессии они устаревают
        out.append('<p class="cap">Числа на момент открытия страницы</p>')
    out.append("</div>")
    if dif:
        out.append(v.di("повторим трудные слова"))
    out.append("</section>")
    if servido:
        return out + _palabras_servido()
    todas = len(pal)
    if todas > LISTA_MAX:   # новые слова: большой словарь не тормозит файл панели
        nuevas_ids = set(sorted((w["id"] for w in pal), reverse=True)[:LISTA_MAX])
        pal = [w for w in pal if w["id"] in nuevas_ids]
    lista = []
    for w in pal:
        ej = w.get("ejemplos") or []
        ej = f'<div class="ex es" lang="es">{e(_ejemplo(ej[0], w))}</div>' if ej else ""
        tw = [t for t in w.get("tags") or [] if t in lexico.CERRADAS]
        c = _campo(w)
        mk = '<div class="cap mk"><b class="k3"></b>трудное</div>' if w["id"] in dif else ""
        lista.append(f'<li class="w" data-campo="{c or ""}" data-tags="{e(" ".join(tw))}" data-dificil="{int(w["id"] in dif)}">'
                     f'<div><div class="es wd" lang="es">{e(w["es"])}</div>{mk}</div><div><div>{e(", ".join(w["ru"]))}</div>{ej}</div>'
                     + (f'<span class="cap es" lang="es">{e(lexico.nombre(c))}</span>' if c else "<span></span>") + "</li>")
    campos = sorted({c for w in pal if (c := _campo(w))})
    filtros = []
    if dif:
        filtros.append(f'<label class="sel"><select id="f-dificil" data-fp="dificil" aria-label="Какие слова"><option value="">Все слова {_n(todas)}</option>'
                       f'<option value="1">Трудные {len(dif)}</option></select>{_chev()}</label>')
    if campos:
        filtros.append('<label class="sel"><select id="f-campo" data-fp="campo" aria-label="Тема слова"><option value="">Все темы</option>'
                       + "".join(f'<option value="{c}" lang="es">{e(lexico.nombre(c))}</option>' for c in campos) + f"</select>{_chev()}</label>")
    out += ['<div class="tools">', '<label class="search"><svg aria-hidden="true" focusable="false"><use href="#i-search"/></svg>'
            '<input type="search" id="buscar" placeholder="Слово, перевод или тема" aria-label="Поиск по словарю" autocomplete="off"></label>',
            *filtros, "</div>", '<noscript><p class="cap">Поиск и фильтры работают только при включенном JavaScript</p></noscript>',
            '<ul class="list" id="lista" role="list" aria-label="Список слов">', *lista, "</ul>",
            '<p class="cap nada" id="nada" role="status" hidden>Ничего не нашлось</p>']
    if todas > LISTA_MAX:
        out.append(f'<p class="cap nada">Здесь {LISTA_MAX} новых слов из {todas}. Весь словарь с поиском - в панели,'
                   f' которую открывает репетитор: {"скажите" if v.vy else "скажи"} ему «открой панель»</p>')
    return out


def dashboard_html(ctx, d, cur, mapa=None, pal=None, servido: bool = False) -> str:
    """servido - страница сервера панели: CSS и JS отдельными адресами (CSP без inline), в файле - внутри страницы."""
    e = html.escape
    v = _Vista(ctx, d, cur)
    p = v.p
    ahora = ctx.clock().astimezone(ctx.tz)
    pal = pal or _orden(d)
    out = ["<!DOCTYPE html>", f"<!-- {WARNING} -->", '<html lang="ru">', "<head>", '<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           '<meta name="color-scheme" content="light dark">',
           f"<title>{e(p.get('nombre') or 'Прогресс в испанском')}</title>",
           '<link rel="stylesheet" href="/static/panel.css">' if servido else f"<style>\n{CSS}\n</style>", "</head>", "<body>", SPRITE,
           '<div class="wrap">', "<header>", f"<h1>{'Ваш' if v.vy else 'Твой'} прогресс в испанском</h1>",
           f'<p class="cap">Обновлено {_corta(ahora.date())}, {ahora:%H:%M}</p>']
    if not _dias_activos(ctx, d):
        out.append(f'<p class="say intro">Здесь будет {"ваш" if v.vy else "твой"} прогресс: темы по уровням, частые ошибки и словарь. '
                   f'Пока занятий не было - {"скажите" if v.vy else "скажи"} репетитору «hola».</p>')
    out.append("</header>")
    # radio стоят до ряда вкладок и main: на этом держится селектор ~
    tabs = TABS_SERVIDO if servido else TABS
    out += [f'<input type="radio" name="tab" id="tab-{k}" class="tab-in"{" checked" if i == 0 else ""}>' for i, (k, _) in enumerate(tabs)]
    nombres = {k: t for k, t in tabs} | {"palabras": f"Словарь <span>{_n(len(d.vocab['palabras']))}</span>"}
    out += ['<div class="tabrow">', '<nav class="tabs" aria-label="Разделы">'
            + "".join(f'<label for="tab-{k}">{nombres[k]}</label>' for k, _ in tabs) + "</nav>"]
    if servido and not store.is_anki(p):
        out.append(_ajustes(v))
    out += ["</div>", "<main>"]
    paneles = {"hoy": lambda: _tab_hoy(v, pal), "tarjetas": lambda: _tab_tarjetas(v),
               "temas": lambda: _tab_temas(v, mapa or _mapa(d.state, cur)), "errores": lambda: _tab_errores(v),
               "palabras": lambda: _tab_palabras(v, pal, servido)}
    for k, _ in tabs:
        out += [f'<div id="p-{k}" class="panel">', *paneles[k](), "</div>"]
    out += ["</main>", "</div>", '<script src="/static/panel.js"></script>' if servido else f"<script>\n{JS}\n</script>",
            "</body>", "</html>"]
    return "\n".join(out) + "\n"


def render_all(ctx, d) -> None:
    cur = curriculum.load(ctx.curriculum_path)
    mapa, pal = _mapa(d.state, cur), _orden(d)
    fallo = None
    for name, hacer in (("progreso.md", lambda: progreso_md(ctx, d, cur, mapa)),
                        ("vocabulario.md", lambda: vocabulario_md(d, pal)),
                        ("dashboard.html", lambda: dashboard_html(ctx, d, cur, mapa, pal))):
        try:  # сбой одного файла не оставляет старыми остальные
            text, dest = hacer(), ctx.root / name
            if not (name.endswith(".md") and dest.is_file() and dest.read_text("utf-8") == text):
                store.write_atomic(dest, text)
        except Exception as exc:
            fallo = fallo or exc
    if fallo:
        raise fallo


def abrir(path: Path) -> bool:
    try:
        if sys.platform == "win32":
            os.startfile(path)
            return True
        if sys.platform == "darwin":
            return subprocess.run(["open", str(path)], capture_output=True).returncode == 0
        # xdg-open бывает родителем браузера: ожидание его вывода висело бы до закрытия окна
        p = subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        try:   # быстрый выход - ответ xdg-open (нет браузера, нет экрана); дольше - он и есть открытая программа
            return p.wait(timeout=2) == 0
        except subprocess.TimeoutExpired:
            return True
    except OSError:
        return False


def cmd_panel(ctx, args, _stdin):
    """Панель с карточками через локальный сервер; сервер не поднялся - статичная панель и строка с причиной."""
    from tutorlib import servidor   # здесь: servidor импортирует render
    destino = servidor.validar_ir(getattr(args, "ir", None))
    store.load(ctx)   # отказ 11/12 до замка запуска и servidor.json: при отказе ничего не создано
    try:
        url = servidor.url_panel(ctx, destino)
    except servidor.Fallo as e:
        with store.locked(ctx):
            render_all(ctx, store.load(ctx))
        ok = abrir(ctx.root / "dashboard.html")
        print(f"Карточки в панели не запустились: {e.line}. "
              + ("Открыта панель без карточек; " if ok else "Открой dashboard.html в папке занятий; ")
              + "повтори «открой панель», а если не поможет - напиши «диагностика».", file=ctx.out)
        return 0
    if servidor.navegador(url):
        print(f"Панель открыта в браузере. Если окно не появилось, открой ссылку: {url}", file=ctx.out)
    else:
        print(f"Браузер не открылся: открой ссылку на панель: {url}", file=ctx.out)
    return 0


def _bloque(ctx, _d) -> None:
    bloque.ensure_for(ctx)


store.after_commit.extend([render_all, _bloque])
def _setup_panel(sub):
    p = sub.add_parser("panel")
    p.add_argument("--ir", default=None)
    p.set_defaults(_func=cmd_panel)


cli.register("panel", _setup_panel)
