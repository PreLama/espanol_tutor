// Карточки и словарь на странице сервера панели (план карточек, этап 4). Данные - только через textContent и
// createElement, разметка из строк не собирается. Общее со скриптом сервера: api, guardar, sinGuardar, aviso, ancla.
const $ = (id) => document.getElementById(id);
function el(tag, props, ...hijos) {
  const x = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "text") x.textContent = v;
    else if (k === "class") x.className = v;
    else if (k.startsWith("on")) x.addEventListener(k.slice(2), v);
    else if (v === true) x.setAttribute(k, "");
    else if (v !== false && v != null) x.setAttribute(k, v);
  }
  for (const h of hijos) if (h != null && h !== false) x.append(h);
  return x;
}
const clave = () => crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2);
const MESES = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
function fecha(iso) {   // день YYYY-MM-DD или время ISO
  const d = iso.length === 10 ? new Date(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10)) : new Date(iso);
  const hoy = new Date(), dias = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) -
    new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate())) / 86400000);
  if (dias === 0) return "сегодня";
  if (dias === 1) return "завтра";
  if (dias === -1) return "вчера";
  return d.getDate() + " " + MESES[d.getMonth()] + (d.getFullYear() !== hoy.getFullYear() ? " " + d.getFullYear() : "");
}
const plazo = (iso) => iso <= new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10)
  ? "сегодня" : fecha(iso);   // срок в прошлом - карточка уже в очереди дня
const teclas = () => localStorage.getItem("tutor-teclas") !== "0";
function cabecera(texto) {   // строка «Карточки: ...» в шапке (скрипт сервера)
  let p = $("r-cabecera");
  if (!p) {   // ответ /api/estado скрипта сервера еще не пришел: строку ставит панель, сервер ее не трогает
    p = el("p", {class: "cap stat", id: "r-cabecera", role: "status"});
    document.querySelector("header").append(p);
  }
  p.textContent = "Карточки: " + texto;
}

// --- повтор: колода, карта на столе, сброс ---------------------------------------------------------------------------
const NOTAS = [["fallo", "Не помню", "1"], ["pista", "С трудом", "2"], ["ok", "Помню", "3"], ["facil", "Легко", "4"]];
const VEREDICTO = {exacto: "Верно", tilde: "Верно, но с ошибкой в тильде", articulo: "Артикль или род не тот",
  casi: "Почти: одна буква", no: "Неверно"};
const LETRAS = ["á", "é", "í", "ó", "ú", "ü", "ñ", "¿", "¡"];
const R = {cola: [], i: 0, fase: null, t0: 0, ocupado: false, hechas: [], tope: 3, sug: 2, resp: null, fin: false, nuevas: 0,
  reparto: 0};
const repaso = $("repaso");
const RM = matchMedia("(prefers-reduced-motion: reduce)");
const EASE = "cubic-bezier(0.23,1,0.32,1)", DUR = 600;
const UI = {z: []};   // кнопки и поле повтора: создаются один раз, состояние меняет только видимость наборов

// строка состояния под столом: части - текст и узлы, испанское слово идет со своим lang (иначе его читает русский голос)
function estado(...partes) { $("r-estado").replaceChildren(...partes.filter(Boolean)); }
const enLengua = (texto, lengua) => el("span", {lang: lengua, text: texto});
const palabra = (c) => c.tarjeta === "gen" ? enLengua(c.reverso, "es") : enLengua(c.frente, c.tarjeta === "rec" ? "es" : "ru");
const GENEROS = ["el", "la"];
function boton(texto, tecla, accion, extra) {
  return el("button", {type: "button", class: "btn", "aria-keyshortcuts": tecla, onclick: accion, ...extra},
    texto + " ", tecla ? el("kbd", {"aria-hidden": "true", text: tecla === "Space" ? "пробел" : tecla}) : null);
}
function deshacerBoton() {
  const b = boton("Отменить", "Z", deshacer, {class: "btn z"});
  UI.z.push(b);
  return b;
}
function enfocar(x) {   // фокус - если ученик уже в повторе: фокус потерян с прежней кнопкой или стоит на вкладке «Карточки»
  const a = document.activeElement;   // (браузер сам ставит его на radio из #tab-tarjetas при загрузке)
  if (x && $("tab-tarjetas").checked && (!a || a === document.body || a.id === "tab-tarjetas" || repaso.contains(a)))
    x.focus({preventScroll: true});
}

// наборы кнопок лежат в одной ячейке и прячутся visibility: смена состояния не двигает стол
function armar() {
  const acts = $("r-acts");
  const juego = (nombre, ...hijos) => acts.append(el("div", {class: "act off", "data-st": nombre, inert: true}, ...hijos));
  // кнопки и поле описаны картой: экранный диктор читает слово вместе с кнопкой, на которую встал фокус
  UI.ver = boton("Показать ответ", "Space", revelar, {class: "btn prim", "aria-describedby": "r-fq"});
  juego("frente", el("div", {class: "brow"}, UI.ver, deshacerBoton()));
  UI.notas = NOTAS.map(([r, t, k]) => boton(t, k, () => calificar(r), {"aria-describedby": "r-ans"}));
  juego("notas", el("div", {class: "grades"}, ...UI.notas, deshacerBoton()));
  UI.resp = el("input", {id: "r-resp", type: "text", autocomplete: "off", autocorrect: "off", autocapitalize: "off",
    spellcheck: "false", "aria-describedby": "r-fq"});
  UI.resp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing && !UI.resp.readOnly) { e.preventDefault(); comprobar(); }
  });
  UI.rotulo = el("label", {class: "cap", for: "r-resp"});
  UI.art = el("span", {class: "pre", lang: "es"});
  UI.letras = el("div", {class: "tl", role: "group", "aria-label": "Буквы с тильдой"},
    ...LETRAS.map((x) => el("button", {type: "button", class: "btn", lang: "es", text: x, onclick: () => {
      if (UI.resp.readOnly) return;
      UI.resp.setRangeText(x, UI.resp.selectionStart, UI.resp.selectionEnd, "end");
      UI.resp.focus();
    }})));
  juego("escribir", el("div", {class: "typ"}, el("div", {class: "fld"}, UI.rotulo, el("div", {class: "field"}, UI.art, UI.resp)),
    boton("Проверить", "Enter", comprobar, {class: "btn prim"}), deshacerBoton()), UI.letras);
  UI.gen = GENEROS.map((a, i) => boton(a, String(i + 1), () => elegir(a), {lang: "es", "aria-describedby": "r-fq"}));
  juego("genero", el("div", {class: "brow"}, ...UI.gen, deshacerBoton()));
  juego("vacio", el("div", {class: "brow"}, deshacerBoton()));
  // высота вердикта сдвигает оценки вниз внутри уже занятого места
  new ResizeObserver(() => acts.style.setProperty("--say", $("r-estado").offsetHeight + "px")).observe($("r-estado"));
}

function fase(f) {
  R.fase = f;
  const juego = f === "reverso" || f === "propuesta" ? "notas" : f || "vacio", acts = $("r-acts");
  acts.dataset.st = f || "vacio";
  for (const x of acts.querySelectorAll(".act")) {
    const on = x.dataset.st === juego;
    x.classList.toggle("off", !on);
    x.inert = !on;
  }
  for (const b of UI.z) b.disabled = !R.hechas.length;
  // очередь кончилась - фокус на столе, не на «Отменить»: лишний пробел по привычке не отменит последний ответ; Z работает
  // у рода фокус на столе, не на «el»: Enter по привычке не выберет артикль за ученика
  enfocar(f === "escribir" ? UI.resp : f === "frente" ? UI.ver : f && f !== "genero" ? UI.notas[R.sug] : repaso);
}

// лицо карты: угловые индексы (вид карточки и язык лица), слово, пример
function cara(c, atras) {
  const es = c.tarjeta === "gen" || (atras ? c.tarjeta === "prod" : c.tarjeta === "rec");
  const tipo = c.tipo === "ФОРМА" ? "форма" : c.tipo, k = c.nueva && !atras ? tipo + ", новая" : tipo;
  const idx = (cls, oculto) => el("p", {class: cls, "aria-hidden": oculto ? "true" : null},
    el("span", {class: "k", text: k}), el("span", {class: "d", text: es ? "ES" : "RU"}));
  const texto = atras ? c.reverso : c.frente;
  const mid = el("div", {class: "mid"}, el("p", {class: "word" + (es ? " es" : "") + (texto.length > 10 ? " long" : ""),
    lang: es ? "es" : "ru", text: texto}));
  if (c.traduccion && !atras) mid.append(el("p", {class: "ex", text: c.traduccion}));
  if (c.ejemplo && (atras ? c.tarjeta !== "prod" : c.tarjeta === "prod")) mid.append(el("p", {class: "ex es", lang: "es", text: c.ejemplo}));
  if (atras && c.nota) mid.append(el("p", {class: "ex", text: c.nota}));
  return el("div", {class: "in" + (atras ? " ans" : ""), id: atras ? "r-ans" : null}, idx("idx"), mid, idx("idx bot", true));
}
function voltear(si) {
  $("r-flip").classList.toggle("open", si);
  $("r-fq").setAttribute("aria-hidden", String(si));
  $("r-fa").setAttribute("aria-hidden", String(!si));
}
function pilas() {
  const resto = Math.max(R.cola.length - R.i - (R.i < R.cola.length ? 1 : 0), 0), capas = repaso.querySelectorAll("#r-deck .pc");
  capas.forEach((p, j) => { p.hidden = j < capas.length - Math.min(resto, capas.length); });
  $("r-deck-n").textContent = resto;
  $("r-disc-n").textContent = R.hechas.filter((h) => h.lico).length;
}
function cimaSbros() {   // верхняя карта сброса: последняя оцененная выше «Не помню», лицом вверх
  const ult = R.hechas.filter((h) => h.lico).pop(), top = $("r-top");
  top.replaceChildren(...(ult ? [ult.lico.cloneNode(true)] : []));
  top.hidden = !ult;
}
// один и тот же список функций в начале и конце: браузер ведет каждую отдельно, без кривых дуг
const tf = (x = 0, y = 0, k = 1, z = 0, ry = 0) => `translate(${x}px, ${y}px) scale(${k}) rotate(${z}deg) rotateY(${ry}deg)`;
// сдвиг и масштаб от карты на столе к стопке; стопка скрыта на узком экране - карта летит на месте
function hacia(destino, ry) {
  const a = destino.getBoundingClientRect(), b = repaso.querySelector(".hand").getBoundingClientRect();
  if (!a.width || !b.width) return tf(0, 0, 0.6, 0, ry);
  return tf(a.left + a.width / 2 - b.left - b.width / 2, a.top + a.height / 2 - b.top - b.height / 2, a.width / b.width, 0, ry);
}
// сдача: из колоды карта едет рубашкой вверх и переворачивается; после отмены возвращается из сброса лицом вверх
function repartir(c, desde) {
  const flip = $("r-flip"), fa = $("r-fa"), deSbros = desde.id === "r-disc", yo = ++R.reparto;
  for (const a of flip.getAnimations()) a.cancel();   // прежняя сдача еще летит: новая начинается с места
  $("r-tilt").style.transform = "";
  $("r-fq").replaceChildren(cara(c, false));
  fa.querySelector(".ans").replaceWith(cara(c, true));
  fa.classList.add("rub");
  flip.classList.add("sin");
  voltear(false);
  void flip.offsetWidth;
  flip.classList.remove("sin");
  // рубашку снимает только своя сдача: конец прежней не откроет ответ новой карты посреди полета
  const listo = () => { if (yo === R.reparto) fa.classList.remove("rub"); };
  if (RM.matches || deSbros) listo();
  if (RM.matches) return;
  flip.animate([{transform: hacia(desde, deSbros ? 0 : 180)}, {transform: tf()}], {duration: DUR, easing: EASE})
    .finished.then(() => { if (!deSbros) listo(); }, listo);
}
// «Не помню» кладет карту под колоду рубашкой вверх, остальные оценки - в сброс лицом вверх; сброс обновляется по прилете
function fuera(aColoda) {
  if (RM.matches) return cimaSbros();
  const tilt = $("r-tilt"), flip = $("r-flip");
  // наклон снимается сразу, без перехода: иначе улетающая и новая карты качаются вместе со столом
  tilt.classList.add("sin");
  tilt.style.transform = "";
  void tilt.offsetWidth;
  tilt.classList.remove("sin");
  const g = flip.cloneNode(true);
  g.removeAttribute("id");
  for (const x of g.querySelectorAll("[id]")) x.removeAttribute("id");
  g.className = "ghost";
  g.setAttribute("aria-hidden", "true");
  if (aColoda) {
    const f = g.querySelector(".f");
    f.classList.add("rub");
    f.replaceChildren($("r-fa").querySelector(".rubi").cloneNode(true));
    f.firstChild.className = "in";
  }
  tilt.before(g);   // улетающая карта лежит под новой: новая сдается поверх
  const fin = () => { g.remove(); cimaSbros(); };
  g.animate([{transform: tf(0, 0, 1, 0, 180), opacity: 1},
    {transform: hacia($(aColoda ? "r-deck" : "r-disc"), 360), opacity: aColoda ? 0 : 1}], {duration: DUR, easing: EASE})
    .finished.then(fin, fin);
}

async function cargar(linea = "") {   // linea - строка состояния после загрузки
  if (R.ocupado) return;   // ответ еще уходит на сервер: очередь не подменяется под ним
  R.ocupado = true;
  try {
    const c = await api("/api/cola");
    R.cola = [...c.tarjetas, ...c.repetir];
    R.i = 0;
    R.hechas = [];
    estado(linea);
    cimaSbros();
    mostrar($("r-deck"));
  } catch (e) {
    $("r-cuenta").textContent = e.linea || "Карточки не загрузились";
  } finally {
    R.ocupado = false;
  }
}

function mostrar(desde) {
  const n = R.cola.length - R.i;
  cabecera(n ? "на сегодня " + n : "на сегодня все");
  pilas();
  R.resp = null;
  if (!n) return vacio();
  const c = R.cola[R.i];
  $("r-tilt").hidden = false;
  $("r-slot").hidden = true;
  R.t0 = performance.now();
  if (c.escribir) {
    UI.resp.value = "";
    UI.resp.readOnly = false;
    UI.resp.lang = c.tarjeta === "rec" ? "ru" : "es";
    UI.rotulo.textContent = c.tarjeta === "rec" ? "Перевод" : "Слово по-испански";
    UI.letras.classList.toggle("off", c.tarjeta === "rec");
    UI.art.textContent = c.articulo || "";
    UI.art.hidden = !c.articulo;
  }
  repartir(c, desde);
  fase(c.escribir ? "escribir" : c.tarjeta === "gen" ? "genero" : "frente");
}

function notas(tope, sug = 2) {   // tope - выше этой оценки ученик не ставит, sug - предложенная (Enter)
  R.tope = tope;
  R.sug = sug;
  UI.notas.forEach((b, i) => {
    b.disabled = i > tope;
    b.classList.toggle("prim", i === sug);
  });
}

function revelar() {
  if (R.fase !== "frente") return;
  voltear(true);
  notas(3);
  fase("reverso");
}

async function comprobar() {
  const c = R.cola[R.i], inp = UI.resp;
  if (R.fase !== "escribir" || R.ocupado || inp.readOnly) return;
  R.ocupado = true;
  try {
    const v = await api("/api/comprobar", {pid: c.pid, tarjeta: c.tarjeta, resp: inp.value, n: c.n});
    const lengua = c.tarjeta === "rec" ? "ru" : "es", dicho = inp.value.trim() && [c.articulo, inp.value.trim()].filter(Boolean).join(" ");
    R.resp = dicho || inp.value;
    inp.readOnly = true;
    estado(VEREDICTO[v.veredicto], ...(v.veredicto === "exacto" ? [] : [". Твой ответ: ", dicho ? enLengua(dicho, lengua) : "пусто",
      ", верно: ", enLengua(v.respuestas.join(", "), lengua)]));
    voltear(true);
    const s = NOTAS.findIndex(([r]) => r === v.propuesta);
    notas(v.veredicto === "exacto" ? 3 : s, s);   // точный ответ можно оценить и «Легко», остальные - не выше предложенной
    fase("propuesta");
  } catch (e) {
    estado(e.linea || "Ответ не проверен: связь с репетитором прервалась");
  } finally {
    R.ocupado = false;
  }
}

// род: верный артикль - сразу «Помню», неверный - ответ на обороте и только «Не помню»
function elegir(a) {
  const c = R.cola[R.i];
  if (R.fase !== "genero" || R.ocupado || !c) return;
  R.resp = a;
  voltear(true);
  if (a === c.respuestas[0]) {
    notas(3);
    fase("propuesta");   // ответ не дошел до сервера - на столе остаются оценки, Enter повторит «Помню»
    return calificar("ok");
  }
  estado("Неверно: ", enLengua(c.reverso, "es"));
  notas(0, 0);
  fase("propuesta");
}

async function calificar(r) {
  const c = R.cola[R.i], i = NOTAS.findIndex(([x]) => x === r);
  if (R.ocupado || !c || !["reverso", "propuesta"].includes(R.fase) || i > R.tope) return;
  const cuerpo = {pid: c.pid, tarjeta: c.tarjeta, r, clave: clave(), ms: Math.round(performance.now() - R.t0)};
  if (R.resp) cuerpo.resp = R.resp;
  R.ocupado = true;
  let res;
  try {
    res = await guardar("/api/responder", cuerpo);
  } catch (e) {
    estado(e.linea || "Ответ не сохранен");
    return;
  } finally {
    R.ocupado = false;
  }
  // проваленная карточка возвращается в конце сессии до верного ответа; эти ответы сервер пишет как практику
  const copia = r === "fallo" ? {...c, nueva: false} : null;
  if (copia) R.cola.push(copia);
  const lico = copia ? null : $("r-fq").firstChild.cloneNode(true);   // в сброс ложится та же карта лицом вверх
  R.hechas.push({c, copia, res, cuerpo, lico});
  R.i++;
  R.fin = false;
  fuera(!!copia);
  const antes = !res ? "Ответ не сохранен: нет связи с репетитором" : res.abrio_prod ? "Слово закрепилось: открыта карточка RU-ES"
    : copia ? "карточка вернется в конце" : res.due && !res.practica ? "следующий повтор " + fecha(res.due) : "";
  estado(...(antes && res ? [palabra(c), ": " + antes] : [antes]));   // строка о прошлой карточке: с ее словом, чтобы не читалась как о новой
  mostrar($("r-deck"));
}

async function deshacer() {
  if (R.ocupado || !R.hechas.length) return;
  const h = R.hechas[R.hechas.length - 1];
  // практика (повтор проваленной в тот же день) расписание не меняла: сервер гасит только ее строку, по clave
  if (h.res) {
    R.ocupado = true;
    try {
      if (await guardar("/api/deshacer", h.res.practica ? {pid: h.c.pid, clave: h.cuerpo.clave} : {pid: h.c.pid}) === null) { estado("Отмена не сохранена: нет связи с репетитором"); return; }
    } catch (e) {
      estado(e.linea || "Ответ не отменен");
      return;
    } finally {
      R.ocupado = false;
    }
  } else {   // ответ не дошел до сервера: убрать из несохраненных
    const k = sinGuardar.findIndex((x) => x.cuerpo === h.cuerpo);
    if (k >= 0) { sinGuardar.splice(k, 1); aviso(); }
  }
  for (const g of repaso.querySelectorAll(".ghost")) for (const a of g.getAnimations()) a.cancel();   // призрак не летит навстречу возвращенной карте
  R.hechas.pop();
  if (h.copia) R.cola.splice(R.cola.lastIndexOf(h.copia), 1);
  R.i--;
  estado("Ответ отменен");
  cimaSbros();
  mostrar($(h.lico ? "r-disc" : "r-deck"));   // карта возвращается оттуда, куда легла
}

async function vacio() {
  $("r-tilt").hidden = true;
  $("r-slot").hidden = false;
  $("r-cuenta").textContent = "На сегодня все";
  $("r-hint").textContent = "";
  fase(null);
  if (R.hechas.length && !R.fin) {   // конец сессии: dashboard.html и progreso.md перерисовываются
    R.fin = true;
    api("/api/fin", {}).catch(() => {});
  }
  try {
    const e = await api("/api/estado");
    R.nuevas = e.nuevas_pendientes || 0;
  } catch (e) { /* строка о связи уже в шапке */ }
  if (R.i < R.cola.length) return;   // пока ждали, ученик отменил ответ
  $("r-hint").textContent = R.nuevas ? "Новых слов ждут очереди: " + R.nuevas + ". Они придут в следующие дни"
    : "Новых слов в очереди нет: они появятся после уроков";
}

if (repaso) {
  armar();
  // клавиши - на всей странице, пока открыта вкладка «Карточки»: фокус может стоять на вкладке или на пустом месте
  document.addEventListener("keydown", (e) => {
    if (!$("tab-tarjetas").checked) return;
    // удержанный Enter: фокус уже на новой кнопке, автоповтор нажал бы ее без спроса
    if (e.repeat && (e.key === "Enter" || e.key === " ") && repaso.contains(e.target)) { e.preventDefault(); return; }
    if (!teclas() || e.repeat || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || R.ocupado) return;
    const t = e.target instanceof Element ? e.target : document.body;
    if (t.closest('input:not([type="radio"]), textarea, select, summary, a, .set')) return;   // поля и настройки: клавиши - их
    const enter = e.key === " " || e.key === "Enter";
    if (enter && t.closest("button")) return;   // пробел и Enter на кнопке - ее собственное нажатие, иначе оценка ушла бы дважды
    const n = /^(Digit|Numpad)([1-4])$/.exec(e.code);
    if (enter && R.fase === "frente") revelar();
    else if (enter && R.fase === "reverso") calificar("ok");
    else if (enter && R.fase === "propuesta") calificar(NOTAS[R.sug][0]);
    else if (n && (R.fase === "reverso" || R.fase === "propuesta")) calificar(NOTAS[n[2] - 1][0]);
    else if (n && R.fase === "genero" && GENEROS[n[2] - 1]) elegir(GENEROS[n[2] - 1]);
    else if (e.code === "KeyZ") deshacer();
    else return;
    e.preventDefault();
  });
  // наклон за курсором: только мышь и без «меньше движения»
  const tilt = $("r-tilt");
  if (matchMedia("(hover: hover) and (pointer: fine)").matches) {
    tilt.addEventListener("pointermove", (e) => {
      if (RM.matches || $("r-flip").getAnimations().length || repaso.querySelector(".ghost")) return;
      const b = tilt.getBoundingClientRect(), x = (e.clientX - b.left) / b.width - 0.5, y = (e.clientY - b.top) / b.height - 0.5;
      tilt.style.transform = `translateY(-4px) rotateX(${(-y * 10).toFixed(2)}deg) rotateY(${(x * 12).toFixed(2)}deg)`;
    });
    tilt.addEventListener("pointerleave", () => { tilt.style.transform = ""; });
  }
  // плашка настроек лежит поверх стола: закрывается щелчком мимо и по Escape
  const ajustes = document.querySelector(".set details");
  document.addEventListener("pointerdown", (e) => { if (ajustes.open && !ajustes.contains(e.target)) ajustes.open = false; });
  ajustes.addEventListener("focusout", (e) => { if (ajustes.open && e.relatedTarget && !ajustes.contains(e.relatedTarget)) ajustes.open = false; });
  ajustes.addEventListener("toggle", () => { if (ajustes.open) $("aj-estado").textContent = ""; });
  ajustes.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && ajustes.open) { ajustes.open = false; ajustes.querySelector("summary").focus(); }
  });
  const sw = $("aj-teclas");
  const aplicar = () => {   // клавиши выключены - кнопки не обещают их и диктору
    repaso.classList.toggle("sin-teclas", !teclas());
    for (const b of repaso.querySelectorAll("[data-k], [aria-keyshortcuts]")) {
      b.dataset.k = b.dataset.k || b.getAttribute("aria-keyshortcuts");
      if (teclas()) b.setAttribute("aria-keyshortcuts", b.dataset.k); else b.removeAttribute("aria-keyshortcuts");
    }
  };
  sw.checked = teclas();
  aplicar();
  sw.addEventListener("change", () => { localStorage.setItem("tutor-teclas", sw.checked ? "1" : "0"); aplicar(); });
  $("aj-guardar").addEventListener("click", async () => {
    const minutos = $("aj-minutos").value.trim();
    try {
      await api("/api/ajustes", {respuesta: $("aj-respuesta").value, minutos_dia: /^\d+$/.test(minutos) ? +minutos : minutos});
      $("aj-estado").textContent = "Сохранено";
      ajustes.open = false;   // плашка не держит фокус: клавиши повтора снова работают, повторный Enter не сбросит отмену
      repaso.focus({preventScroll: true});
      cargar("Настройки сохранены");
    } catch (e) {
      $("aj-estado").textContent = e.linea || "Не сохранено: нет связи с репетитором";
    }
  });
  cargar();
}

// --- словарь --------------------------------------------------------------------------------------------------------
const D = {offset: 0, seq: 0, meta: null, ficha: null};
const ESTADOS = {nueva: "новое", aprendiendo: "учится", madura: "прочное", debil: "слабое", sanguijuela: "пиявка",
  pausa: "на паузе", hoy: "повтор сегодня"};
const NOTA_RU = {ok: "помню", pista: "с трудом", fallo: "не помню", facil: "легко", visto: "верно в упражнении",
  adelantar: "ошибка в упражнении"};
const FUENTE_RU = {panel: "панель", chat: "чат", anki: "Anki", ejercicio: "упражнение"};
const q = $("d-q");

function filaPalabra(f) {
  // «повтор сегодня» уже в состоянии: срок дня второй раз не пишется
  const v = [f.estado.map((x) => ESTADOS[x] || x).join(", "), f.due && !f.estado.includes("hoy") ? "повтор " + plazo(f.due) : ""]
    .filter(Boolean).join(", ");
  return el("li", {class: "w"}, el("a", {class: "es", lang: "es", href: "#palabra:" + f.id, text: f.es}),
    el("span", {class: "ru", text: f.ru.join(", ")}), el("span", {class: "st", text: v}));
}

async function buscar(desde) {
  const my = ++D.seq;
  const off = desde ? D.offset + 50 : 0;   // сдвиг запоминается только после ответа: сбой и двойной клик страницу не пропускают
  $("d-mas").disabled = !!desde;
  let x;
  try {
    x = await api("/api/palabras?" + new URLSearchParams({q: (q.value + " " + $("d-f").value).trim(), offset: off, limit: 50}));
  } catch (e) {
    if (my === D.seq) { $("d-estado").textContent = e.linea || "Поиск не удался"; $("d-mas").disabled = false; }
    return;
  }
  if (my !== D.seq) return;   // ответ на прежний запрос пришел позже нового
  D.offset = off;
  $("d-mas").disabled = false;
  const filas = x.filas.map(filaPalabra);
  if (desde) $("d-filas").append(...filas); else $("d-filas").replaceChildren(...filas);
  if (desde && filas.length) filas[0].querySelector("a").focus();   // кнопка «Показать еще» могла скрыться: фокус - на первое новое слово
  $("d-estado").textContent = x.total ? "Найдено: " + x.total : "Ничего не найдено";
  $("d-mas").hidden = D.offset + x.filas.length >= x.total;
}

async function meta() {
  if (!D.meta) D.meta = await api("/api/etiquetas");
  return D.meta;
}

function estadoTarjeta(c) {
  if (!c.reps) return "новая, еще не повторялась";
  const x = [];
  if (c.due) x.push("следующий повтор " + plazo(c.due));
  x.push("повторов " + c.reps, "забывалось " + c.lapsos);
  if (c.hoy) x.push("сегодня уже была");
  if (c.sanguijuela) x.push("пиявка: забывается намного чаще, чем ожидалось");
  else if (c.debil) x.push("слабая: забывается чаще, чем ожидалось");
  return x.join(", ");
}

function campoEd(nombre, etiqueta, control, ancho) {   // поле правки: подпись над полем; data-campo - для строки ошибки
  control.classList.add("inp");
  control.id = "ed-" + nombre;
  control.dataset.campo = nombre;
  return el("label", {class: "fld" + (ancho ? " all2" : "")}, el("span", {class: "cap", text: etiqueta}), control);
}

function pintarFicha(f, m) {
  const p = f.palabra, forma = !!p.forma, caja = $("d-ficha");
  const h = el("h2", {tabindex: "-1"}, "Слово ", el("span", {class: "es", lang: "es", text: p.es}));
  const filas = [["Состояние", f.estado.map((x) => ESTADOS[x] || x).join(", ")]];
  if (!forma) filas.push(["Узнавание ES-RU", estadoTarjeta(f.tarjetas.rec)]);
  filas.push(["Произведение RU-ES", f.tarjetas.prod.abierta ? estadoTarjeta(f.tarjetas.prod)
    : "откроется, когда слово закрепится в узнавании"]);
  if (f.tarjetas.gen && f.tarjetas.gen.abierta) filas.push(["Род el/la", estadoTarjeta(f.tarjetas.gen)]);
  if (f.hermana_manana) filas.push(["Вторая карточка", "придет не раньше завтра: в один день слово идет одной карточкой"]);
  const reps = f.repasos.slice(-10).reverse().map((r) => el("li", {},
    el("span", {class: "num", text: fecha(r.t)}), el("span", {class: "cap", text: r.tarjeta === "gen" ? "Род" : r.tarjeta === "prod" || forma ? "RU-ES" : "ES-RU"}),
    el("span", {text: (NOTA_RU[r.r] || r.r) + (r.practica && r.src !== "ejercicio" ? ", повтор в тот же день" : "") + (r.resp ? ": " : "")},
      r.resp ? el("span", {lang: "es", text: r.resp}) : null),
    el("span", {class: "cap", text: FUENTE_RU[r.src] || ""})));

  // правка: уходят только измененные поля, ответ сервера рисуется заново (теги нормализуются)
  const es = el("input", {class: "es", lang: "es", value: p.es, spellcheck: "false"});
  const ru = el("textarea", {rows: "3", disabled: forma});
  ru.value = p.ru.join("\n");
  const ej = el("textarea", {class: "es", rows: "3", lang: "es"});
  ej.value = (p.ejemplos || []).join("\n");
  const nota = el("textarea", {rows: "2"});
  nota.value = p.nota || "";
  const campo = el("select", {}, p.campo ? null : el("option", {value: "", text: "не выбрана"}),
    ...Object.entries(m.campos).map(([k, c]) => el("option", {value: k, lang: "es", text: k + ". " + c.es, selected: +k === p.campo})));
  const chev = document.querySelector("#d-lista .sel svg").cloneNode(true);
  const pausa = el("input", {type: "checkbox", checked: !!p.suspendida});
  let tags = [...(p.etiquetas || [])];
  const lista = el("div", {class: "tg"});
  const avisoFicha = (x) => { $("d-ficha-estado").textContent = x; };
  const pintarTags = () => lista.replaceChildren(...tags.map((t) => el("button", {type: "button", class: "btn s",
    "aria-label": t + " x, убрать тег", text: t + " x", onclick: (e) => {
      const i = tags.indexOf(t), vecino = e.currentTarget.nextElementSibling ? i : i - 1;
      tags = tags.filter((x) => x !== t);
      pintarTags();
      avisoFicha("Тег убран: " + t);
      (lista.children[vecino] || nuevo).focus();   // фокус не теряется вместе с убранной кнопкой
    }})));
  pintarTags();
  const dl = el("datalist", {id: "dl-et"}, ...m.etiquetas.map((x) => el("option", {value: x.et})));
  const nuevo = el("input", {list: "dl-et", spellcheck: "false", autocomplete: "off", placeholder: "marcha3::u5"});
  const agregar = () => {
    const t = nuevo.value.trim();
    if (t && !tags.includes(t)) { tags.push(t); pintarTags(); avisoFicha("Тег добавлен"); }
    nuevo.value = "";
  };
  nuevo.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); agregar(); } });
  const error = el("p", {class: "er", id: "ed-error", role: "alert"});
  const lineas = (t) => t.value.split("\n").map((x) => x.trim()).filter(Boolean);
  async function guardarFicha() {
    agregar();   // тег, набранный без Enter, не теряется
    const nuevoP = {es: es.value.trim(), ru: lineas(ru), ejemplos: lineas(ej), etiquetas: tags, nota: nota.value.trim(),
      suspendida: pausa.checked, campo: campo.value ? +campo.value : null};
    const viejo = {es: p.es, ru: p.ru, ejemplos: p.ejemplos || [], etiquetas: p.etiquetas || [], nota: p.nota || "",
      suspendida: !!p.suspendida, campo: p.campo || null};
    const cambios = {};
    for (const k in nuevoP) if (JSON.stringify(nuevoP[k]) !== JSON.stringify(viejo[k]) && !(k === "campo" && nuevoP[k] === null)
      && !(k === "ru" && forma)) cambios[k] = nuevoP[k];
    for (const x of caja.querySelectorAll("[aria-invalid]")) x.removeAttribute("aria-invalid");
    if (!Object.keys(cambios).length) { error.textContent = "Изменений нет"; return; }
    try {
      const r = await api("/api/palabra/" + p.id, cambios);
      D.meta = null;   // новые теги - в подсказку
      pintarFicha(r, await meta()).focus();
      $("d-ficha-estado").textContent = "Сохранено";
      buscar(false);
    } catch (e) {
      error.textContent = e.status === 503 ? "Репетитор сейчас записывает другое: попробуй еще раз" : e.linea || "Не сохранено";
      const c = caja.querySelector(`[data-campo="${(e.linea || "").split(":")[0]}"]`);
      if (c) { c.setAttribute("aria-invalid", "true"); c.setAttribute("aria-describedby", "ed-error"); c.focus(); }
    }
  }
  campo.classList.add("inp");
  campo.id = "ed-campo";
  campo.dataset.campo = "campo";
  const tema = el("label", {class: "fld"}, el("span", {class: "cap", text: "Тема"}), el("span", {class: "sel"}, campo, chev));
  caja.replaceChildren(
    el("div", {class: "fh"}, h, el("p", {class: "cap", id: "d-ficha-estado", role: "status"})),
    el("div", {class: "fb"},
      el("section", {class: "tile", "aria-label": "Состояние слова"},
        el("dl", {class: "dl"}, ...filas.flatMap(([k, v]) => [el("dt", {text: k}), el("dd", {text: v})]))),
      el("section", {class: "tile", "aria-labelledby": "h-rep"}, el("h3", {id: "h-rep", text: "Последние повторы"}),
        reps.length ? el("ul", {class: "rp", role: "list"}, ...reps) : el("p", {class: "cap", text: "Повторов еще не было"}))),
    el("section", {class: "tile edit", "aria-labelledby": "h-ed"}, el("h3", {id: "h-ed", text: "Правка"}),
      el("div", {class: "form"},
        campoEd("es", "Слово", es), tema,
        campoEd("ru", forma ? "Перевод, у формы - метка" : "Перевод, по строке", ru),
        campoEd("ejemplos", forma ? "Примеры, по строке, форма на месте ___" : "Примеры, по строке", ej),
        campoEd("nota", "Заметка", nota, true),
        el("div", {class: "fld all2", role: "group", "aria-labelledby": "l-tags"}, el("span", {class: "cap", id: "l-tags", text: "Теги"}), lista),
        campoEd("etiquetas", "Новый тег, Enter - добавить", nuevo), dl,
        el("div", {class: "fld", role: "group", "aria-labelledby": "l-pausa"}, el("span", {class: "cap", id: "l-pausa", text: "На паузе"}),
          el("label", {class: "chk"}, pausa, el("span", {text: "слово не приходит в повтор"})))),
      error,
      el("div", {class: "botones"}, el("button", {type: "button", class: "btn prim", text: "Сохранить", onclick: guardarFicha}),
        el("button", {type: "button", class: "btn", text: "К списку", onclick: () => { location.hash = "tab-palabras"; }}))));
  return h;
}

function pista(oculta) {   // «Скажи репетитору: повторим трудные слова» не к месту при правке слова
  const p = document.querySelector("#palabras .say");
  if (p) p.hidden = oculta;
}

async function abrirFicha(pid) {
  $("tab-palabras").checked = true;
  try {
    const [f, m] = await Promise.all([api("/api/palabra/" + pid), meta()]);
    D.ficha = pid;
    $("d-lista").hidden = true;
    pista(true);
    $("d-ficha").hidden = false;
    pintarFicha(f, m).focus();
  } catch (e) {
    $("d-estado").textContent = e.linea || "Слово не открылось";
  }
}

function cerrarFicha() {
  if (D.ficha === null) return;
  const pid = D.ficha;
  D.ficha = null;
  $("d-ficha").hidden = true;
  $("d-lista").hidden = false;
  pista(false);
  const a = $("d-filas").querySelector(`a[href="#palabra:${pid}"]`);
  (a || q).focus();
}

function ruta() {
  const m = /^#palabra:([1-9][0-9]{0,8})$/.exec(location.hash);
  if (m && $("d-ficha")) abrirFicha(+m[1]);
  else cerrarFicha();
}

if (q) {
  let espera;
  q.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(() => buscar(false), 250); });
  $("d-f").addEventListener("change", () => buscar(false));
  $("d-mas").addEventListener("click", () => buscar(true));
  addEventListener("hashchange", ruta);
  buscar(false);
  ruta();
}

// переход от репетитора: tutor panel --ir repaso | palabras | palabra:<номер> | buscar:<запрос>
const IR = ancla.get("ir");
if (IR) {
  history.replaceState(null, "", location.pathname);
  if (IR === "repaso") {   // в режиме Anki вкладка - одна строка об Anki
    $("tab-tarjetas").checked = true;
    history.replaceState(null, "", "#tab-tarjetas");
    if (repaso) repaso.focus();
  } else if (IR.startsWith("palabra:") && q) {
    location.hash = IR;
  } else if (q) {
    $("tab-palabras").checked = true;
    history.replaceState(null, "", "#tab-palabras");
    if (IR.startsWith("buscar:")) { q.value = IR.slice(7); buscar(false); }
    q.focus();
  }
}
