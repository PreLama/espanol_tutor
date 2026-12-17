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
function plural(n, f) {
  const k = n % 100 >= 11 && n % 100 <= 14 ? 2 : n % 10 === 1 ? 0 : n % 10 >= 2 && n % 10 <= 4 ? 1 : 2;
  return n + " " + f[k];
}
const MESES = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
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
  const p = $("r-cabecera");
  if (p) p.textContent = "Карточки: " + texto;
}

// --- повтор ---------------------------------------------------------------------------------------------------------
const NOTAS = [["fallo", "Не помню", "1"], ["pista", "С трудом", "2"], ["ok", "Помню", "3"], ["facil", "Легко", "4"]];
const VEREDICTO = {exacto: "Верно", tilde: "Верно, но с ошибкой в тильде", articulo: "Артикль или род не тот",
  casi: "Почти: одна буква", no: "Неверно"};
const LETRAS = ["á", "é", "í", "ó", "ú", "ü", "ñ", "¿", "¡"];
const R = {cola: [], i: 0, fase: null, t0: 0, ocupado: false, hechas: [], tope: 3, resp: null, fin: false, nuevas: 0};
const repaso = $("repaso");

function estado(texto) { $("r-estado").textContent = texto; }
function cuenta() {
  const n = R.cola.length - R.i;
  $("r-cuenta").textContent = "На сегодня: " + plural(n, ["карточка", "карточки", "карточек"]);
  $("r-cuenta").hidden = !n;   // пустая очередь - строка «На сегодня все» ниже
  cabecera(n ? "на сегодня " + n : "на сегодня все");
}
function enfocar(x) {   // фокус - если ученик уже в повторе, фокус потерян с прежней кнопкой или стоит на вкладке «Карточки»
  const a = document.activeElement;   // (браузер сам ставит его на radio из #tab-tarjetas при загрузке)
  if (x && (!a || a === document.body || a.id === "tab-tarjetas" || repaso.contains(a))) x.focus();
}
function boton(texto, tecla, accion, extra) {
  return el("button", {type: "button", class: "btn", "aria-keyshortcuts": tecla, onclick: accion, ...extra},
    texto, tecla ? el("kbd", {"aria-hidden": "true", text: tecla === "Space" ? "пробел" : tecla}) : null);
}
function botones(...bs) {
  const b = $("r-botones");
  b.replaceChildren(...bs.filter(Boolean));
  b.hidden = !b.children.length;
}
function deshacerBoton() { return R.hechas.length ? boton("Отменить", "Z", deshacer) : null; }

async function cargar() {
  try {
    const c = await api("/api/cola");
    R.cola = [...c.tarjetas, ...c.repetir];
    R.i = 0;
    R.hechas = [];
    mostrar();
  } catch (e) {
    $("r-cuenta").textContent = e.linea || "Карточки не загрузились";
  }
}

function mostrar() {
  cuenta();
  R.resp = null;
  if (R.i >= R.cola.length) return vacio();
  const c = R.cola[R.i], cara = $("r-carta");
  R.t0 = performance.now();
  R.fase = c.escribir ? "escribir" : "frente";
  const marcas = el("p", {class: "meta"}, el("span", {class: "chip", text: c.tipo}), c.nueva ? " " : null,
    c.nueva ? el("span", {class: "chip", text: "новая"}) : null);
  const cuerpo = [marcas, el("p", {class: "w", lang: c.tarjeta === "rec" ? "es" : "ru", text: c.frente})];
  if (c.tarjeta === "prod" && c.ejemplo) cuerpo.push(el("p", {class: "ej", lang: "es", text: c.ejemplo}));
  cara.replaceChildren(el("div", {class: "cara"}, ...cuerpo));
  if (c.escribir) {
    const inp = el("input", {class: "buscar", id: "r-resp", lang: c.tarjeta === "rec" ? "ru" : "es", autocomplete: "off",
      autocorrect: "off", autocapitalize: "off", spellcheck: "false", "aria-label": "Ответ",
      placeholder: c.tarjeta === "rec" ? "Перевод" : "Слово по-испански"});
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing && !inp.readOnly) { e.preventDefault(); comprobar(); }
    });
    const letras = c.tarjeta === "rec" ? null : el("div", {class: "chips", role: "group", "aria-label": "Буквы с тильдой"},
      ...LETRAS.map((x) => el("button", {type: "button", class: "btn", lang: "es", text: x, onclick: () => {
        if (inp.readOnly) return;
        inp.setRangeText(x, inp.selectionStart, inp.selectionEnd, "end");
        inp.focus();
      }})));
    cara.append(inp, letras || "");
    botones(boton("Проверить", "Enter", comprobar), deshacerBoton());
    enfocar(inp);
  } else {
    const b = boton("Показать ответ", "Space", revelar);
    botones(b, deshacerBoton());
    enfocar(b);
  }
}

function reverso(c) {
  const x = [el("p", {class: "w", lang: c.tarjeta === "rec" ? "ru" : "es", text: c.reverso})];
  if (c.tarjeta === "rec" && c.ejemplo) x.push(el("p", {class: "ej", lang: "es", text: c.ejemplo}));
  if (c.nota) x.push(el("p", {class: "ej", text: c.nota}));
  $("r-carta").append(el("div", {class: "cara"}, ...x));
}

function notas(tope) {   // tope - индекс предложенной оценки: выше нее ученик не ставит
  R.tope = tope;
  const bs = NOTAS.map(([r, t, k], i) => boton(t, k, () => calificar(r), {disabled: i > tope, class: i === tope && R.fase === "propuesta" ? "btn prop" : "btn"}));
  botones(...bs, deshacerBoton());
  enfocar(bs[R.fase === "propuesta" ? tope : 2]);
}

function revelar() {
  if (R.fase !== "frente") return;
  R.fase = "reverso";
  reverso(R.cola[R.i]);
  notas(3);
}

async function comprobar() {
  const c = R.cola[R.i], inp = $("r-resp");
  if (R.fase !== "escribir" || R.ocupado || !inp) return;
  R.ocupado = true;
  try {
    const v = await api("/api/comprobar", {pid: c.pid, tarjeta: c.tarjeta, resp: inp.value, n: c.n});
    R.resp = inp.value;
    inp.readOnly = true;
    R.fase = "propuesta";
    estado(VEREDICTO[v.veredicto] + (v.veredicto === "exacto" ? "" : ". Ответ: " + v.respuestas.join(", ")));
    reverso(c);
    notas(NOTAS.findIndex(([r]) => r === v.propuesta));
  } catch (e) {
    estado(e.linea || "Ответ не проверен: связь с репетитором прервалась");
  } finally {
    R.ocupado = false;
  }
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
  R.hechas.push({c, copia, res, cuerpo});
  R.i++;
  R.fin = false;
  const antes = !res ? "Ответ не сохранен: нет связи с репетитором" : res.abrio_prod ? "Слово закрепилось: открыта карточка RU-ES"
    : copia ? "карточка вернется в конце" : res.due && !res.practica ? "следующий повтор " + fecha(res.due) : "";
  estado(antes && res ? c.frente + ": " + antes : antes);   // строка о прошлой карточке: с ее словом, чтобы не читалась как о новой
  mostrar();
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
  } else if (!h.res) {   // ответ не дошел до сервера: убрать из несохраненных
    const k = sinGuardar.findIndex((x) => x.cuerpo === h.cuerpo);
    if (k >= 0) { sinGuardar.splice(k, 1); aviso(); }
  }
  R.hechas.pop();
  if (h.copia) R.cola.splice(R.cola.lastIndexOf(h.copia), 1);
  R.i--;
  estado("Ответ отменен");
  mostrar();
}

async function vacio() {
  R.fase = null;
  $("r-carta").replaceChildren();
  botones(deshacerBoton());
  enfocar(repaso.querySelector("#r-botones button") || repaso);   // кнопка с фокусом ушла: Z работает и дальше
  if (R.hechas.length && !R.fin) {   // конец сессии: dashboard.html и progreso.md перерисовываются
    R.fin = true;
    api("/api/fin", {}).catch(() => {});
  }
  try {
    const e = await api("/api/estado");
    R.nuevas = e.nuevas_pendientes || 0;
  } catch (e) { /* строка о связи уже в шапке */ }
  if (R.i < R.cola.length) return;   // пока ждали, ученик отменил ответ
  $("r-carta").replaceChildren(el("p", {class: "msg", text: "На сегодня все"}),
    el("p", {class: "hint", text: R.nuevas ? "Новых слов ждут очереди: " + R.nuevas + ". Они придут в следующие дни"
      : "Новых слов в очереди нет: они появятся после уроков"}));
}

if (repaso) {
  repaso.addEventListener("keydown", (e) => {
    if (!teclas() || e.repeat || e.ctrlKey || e.metaKey || e.altKey || R.ocupado) return;
    const t = e.target.closest("input, textarea, select, button, summary, a");
    if (t && !t.matches("button")) return;   // ввод ответа и поля: клавиши - их
    const enter = e.key === " " || e.key === "Enter";
    if (enter && t) return;   // пробел и Enter на кнопке - ее собственное нажатие, иначе оценка ушла бы дважды
    const n = /^(Digit|Numpad)([1-4])$/.exec(e.code);
    if (enter && R.fase === "frente") revelar();
    else if (enter && R.fase === "reverso") calificar("ok");
    else if (enter && R.fase === "propuesta") calificar(NOTAS[R.tope][0]);
    else if (n && (R.fase === "reverso" || R.fase === "propuesta")) calificar(NOTAS[n[2] - 1][0]);
    else if (e.code === "KeyZ") deshacer();
    else return;
    e.preventDefault();
  });
  const sw = $("aj-teclas");
  const aplicar = () => repaso.classList.toggle("sin-teclas", !teclas());
  sw.checked = teclas();
  aplicar();
  sw.addEventListener("change", () => { localStorage.setItem("tutor-teclas", sw.checked ? "1" : "0"); aplicar(); });
  $("aj-guardar").addEventListener("click", async () => {
    const minutos = $("aj-minutos").value.trim();
    try {
      await api("/api/ajustes", {respuesta: $("aj-respuesta").value, minutos_dia: /^\d+$/.test(minutos) ? +minutos : minutos});
      $("aj-estado").textContent = "Сохранено";
      cargar();
    } catch (e) {
      $("aj-estado").textContent = e.linea || "Не сохранено: нет связи с репетитором";
    }
  });
  cargar();
}

// --- словарь --------------------------------------------------------------------------------------------------------
const D = {offset: 0, seq: 0, meta: null, ficha: null};
const ESTADOS = {nueva: "новое", aprendiendo: "учится", madura: "прочное", debil: "слабое", sanguijuela: "пиявка",
  pausa: "на паузе", hoy: "сегодня в повторе"};
const NOTA_RU = {ok: "помню", pista: "с трудом", fallo: "не помню", facil: "легко", visto: "верно в упражнении",
  adelantar: "ошибка в упражнении"};
const FUENTE_RU = {panel: "панель", chat: "чат", anki: "Anki", ejercicio: "упражнение"};
const q = $("d-q");

function filaPalabra(f) {
  const v = [f.estado.map((x) => ESTADOS[x] || x).join(", "), f.due ? "повтор " + plazo(f.due) : ""].filter(Boolean).join(", ");
  return el("div", {class: "row"}, el("span", {class: "k"}, el("a", {href: "#palabra:" + f.id, lang: "es", text: f.es})),
    el("span", {class: "ru", text: f.ru.join(", ")}), el("span", {class: "v", text: v}));
}

async function buscar(desde) {
  const my = ++D.seq;
  const off = desde ? D.offset + 50 : 0;   // сдвиг запоминается только после ответа: сбой и двойной клик страницу не пропускают
  $("d-mas").disabled = !!desde;
  for (const b of document.querySelectorAll("#d-lista [data-f]")) b.setAttribute("aria-pressed", String(q.value.split(/\s+/).includes(b.dataset.f)));
  let x;
  try {
    x = await api("/api/palabras?" + new URLSearchParams({q: q.value, offset: off, limit: 50}));
  } catch (e) {
    if (my === D.seq) { $("d-estado").textContent = e.linea || "Поиск не удался"; $("d-mas").disabled = false; }
    return;
  }
  if (my !== D.seq) return;   // ответ на прежний запрос пришел позже нового
  D.offset = off;
  $("d-mas").disabled = false;
  const filas = x.filas.map(filaPalabra);
  if (desde) $("d-filas").append(...filas); else $("d-filas").replaceChildren(...filas);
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

function campoEd(nombre, etiqueta, control, ayuda) {
  control.classList.add("ed");
  control.id = "ed-" + nombre;
  control.dataset.campo = nombre;
  return el("label", {class: "row"}, el("span", {class: "k", text: etiqueta + (ayuda ? ", " + ayuda : "")}), control,
    el("span", {class: "v"}));
}

function pintarFicha(f, m) {
  const p = f.palabra, forma = !!p.forma, caja = $("d-ficha");
  const h = el("h3", {tabindex: "-1"}, "Слово ", el("span", {lang: "es", text: p.es}));
  const filas = [["Состояние", f.estado.map((x) => ESTADOS[x] || x).join(", ")]];
  if (!forma) filas.push(["Узнавание ES-RU", estadoTarjeta(f.tarjetas.rec)]);
  filas.push(["Произведение RU-ES", f.tarjetas.prod.abierta ? estadoTarjeta(f.tarjetas.prod)
    : "откроется, когда слово закрепится в узнавании"]);
  if (f.hermana_manana) filas.push(["Вторая карточка", "придет не раньше завтра: в один день слово идет одной карточкой"]);
  const rows = filas.map(([k, v]) => el("div", {class: "row"}, el("span", {class: "k", text: k}), el("span", {class: "ru", text: v}), el("span", {class: "v"})));
  const reps = f.repasos.slice(-10).reverse().map((r) => el("div", {class: "row"},
    el("span", {class: "k", text: fecha(r.t) + ", " + (r.tarjeta === "prod" || forma ? "RU-ES" : "ES-RU")}),
    el("span", {class: "ru", text: (NOTA_RU[r.r] || r.r) + (r.practica && r.src !== "ejercicio" ? ", повтор в тот же день" : "")
      + (r.resp ? ": " : "")}, r.resp ? el("span", {lang: "es", text: r.resp}) : null),
    el("span", {class: "v", text: FUENTE_RU[r.src] || ""})));

  // правка: уходят только измененные поля, ответ сервера рисуется заново (теги нормализуются)
  const es = el("input", {lang: "es", value: p.es, spellcheck: "false"});
  const ru = el("textarea", {rows: "2", disabled: forma});
  ru.value = p.ru.join("\n");
  const ej = el("textarea", {rows: "3", lang: "es"});
  ej.value = (p.ejemplos || []).join("\n");
  const nota = el("textarea", {rows: "2"});
  nota.value = p.nota || "";
  const campo = el("select", {}, p.campo ? null : el("option", {value: "", text: "не выбрана"}),
    ...Object.entries(m.campos).map(([k, c]) => el("option", {value: k, lang: "es", text: k + ". " + c.es, selected: +k === p.campo})));
  const pausa = el("input", {type: "checkbox", checked: !!p.suspendida});
  let tags = [...(p.etiquetas || [])];
  const lista = el("div", {class: "chips", role: "group", "aria-label": "Теги слова"});
  const pintarTags = () => lista.replaceChildren(...tags.map((t) => el("button", {type: "button", class: "chip",
    "aria-label": "Убрать тег " + t, text: t + " x", onclick: () => { tags = tags.filter((x) => x !== t); pintarTags(); }})));
  pintarTags();
  const dl = el("datalist", {id: "dl-et"}, ...m.etiquetas.map((x) => el("option", {value: x.et})));
  const nuevo = el("input", {list: "dl-et", spellcheck: "false", placeholder: "marcha3::u5"});
  const agregar = () => {
    const t = nuevo.value.trim();
    if (t && !tags.includes(t)) { tags.push(t); pintarTags(); }
    nuevo.value = "";
  };
  nuevo.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); agregar(); } });
  const error = el("p", {class: "hint", id: "ed-error", role: "alert"});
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
  caja.replaceChildren(h, el("p", {class: "hint", id: "d-ficha-estado", role: "status"}), ...rows,
    el("h3", {text: "Последние повторы"}), ...(reps.length ? reps : [el("p", {class: "hint", text: "Повторов еще не было"})]),
    el("h3", {text: "Правка"}),
    campoEd("es", "Слово", es), campoEd("ru", "Перевод", ru, forma ? "у формы - метка" : "по строке"),
    campoEd("ejemplos", "Примеры", ej, forma ? "по строке, форма на месте ___" : "по строке"), campoEd("nota", "Заметка", nota), campoEd("campo", "Тема", campo),
    el("div", {class: "row"}, el("span", {class: "k", text: "Теги"}), lista, el("span", {class: "v"})),
    campoEd("etiquetas", "Новый тег", nuevo, "Enter - добавить"), dl,
    el("label", {class: "row"}, el("span", {class: "k", text: "На паузе"}), el("span", {class: "ru"}, pausa, " слово не приходит в повтор"), el("span", {class: "v"})),
    error,
    el("div", {class: "acciones"}, el("button", {type: "button", class: "btn", text: "Сохранить", onclick: guardarFicha}),
      el("button", {type: "button", class: "btn", text: "К списку", onclick: () => { location.hash = "tab-palabras"; }})));
  return h;
}

async function abrirFicha(pid) {
  $("tab-palabras").checked = true;
  try {
    const [f, m] = await Promise.all([api("/api/palabra/" + pid), meta()]);
    D.ficha = pid;
    $("d-lista").hidden = true;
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
  const a = $("d-filas").querySelector(`a[href="#palabra:${pid}"]`);
  if (a) a.focus();
}

function ruta() {
  const m = /^#palabra:([1-9][0-9]{0,8})$/.exec(location.hash);
  if (m && $("d-ficha")) abrirFicha(+m[1]);
  else cerrarFicha();
}

if (q) {
  let espera;
  q.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(() => buscar(false), 250); });
  $("d-mas").addEventListener("click", () => buscar(true));
  for (const b of document.querySelectorAll("#d-lista [data-f]")) b.addEventListener("click", () => {
    const partes = q.value.split(/\s+/).filter(Boolean), i = partes.indexOf(b.dataset.f);
    if (i >= 0) partes.splice(i, 1); else partes.push(b.dataset.f);
    q.value = partes.join(" ");
    buscar(false);
  });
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
