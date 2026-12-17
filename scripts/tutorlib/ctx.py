"""Константы, контекст вызова и поиск папки ученика."""
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable, Mapping, TextIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tutorlib.codigos import DATA_DIR, INSTALL, TutorError


@dataclass(frozen=True)
class Config:
    LOCK_WAIT_S: float = 5.0  # 5.2: окно повторов замка, с
    SNAPSHOT_EVERY_H: int = 6  # 5.2: снимок, если самый свежий старше, ч
    SNAPSHOT_KEEP: int = 10  # 5.2: сколько снимков хранить
    DAY_START_H: int = 4  # 5.2: граница дня, ч
    FIELD_MAX: int = 200  # 5.2, выбор билдера: лимит текстового поля
    RESUMEN_MAX: int = 3000  # 5.2, выбор билдера: лимит resumen_md
    CLASE_MAX: int = 9000  # 5.5: весь JSON clase, чтобы вызов был короче 10 000 символов
    SEARCH_LIMIT: int = 5  # выбор билдера: кандидатов tema buscar
    PRACTICANDO_MIN: int = 2  # 5.3
    DOMINADO_LAST: int = 5  # 5.3
    DOMINADO_OK: int = 4  # 5.3
    DOMINADO_DAYS: int = 3  # было 2: серия блоков по теме дает 3-4 верных за день, без третьего дня «уверенно» выходило за два занятия
    DOMINADO_GAP_H: int = 168  # аудит методики: между первым и последним верным блоком не меньше недели, иначе «уверенно» не проверяет забывание
    DOMINADO_FRESH_D: int = 90  # аудит темпа: «уверенно» идет в счет уровня, пока последний верный блок не старше, дней
    ROLLBACK_LAST: int = 4  # аудит темпа: было 3 - ученик с провалом в каждом третьем блоке держал «уверенно» бессрочно
    ROLLBACK_FAIL: int = 2  # 5.3
    LEVEL_MIN_CHECKED: int = 10  # 5.3
    LEVEL_UP_PCT: int = 70  # 5.3, выбор билдера: порог предложения повышения, %
    LEVEL_MIN_ACTIVOS: tuple[int, ...] = (40, 60, 80)  # аудит темпа: дней с занятиями на A1, A2, B1 до повышения; ожидание без занятий в счет не идет
    PRUEBA_MIN_ITEMS: int = 25  # переходная проверка: меньше пунктов - не проверка
    PRUEBA_OK_PCT: int = 80  # сдана
    PRUEBA_ALTO_PCT: int = 90  # сдана сильно: дней с занятиями нужно вдвое меньше (способный ученик не ждет)
    PRUEBA_ESPERA_D: int = 7  # повтор проверки не раньше, дней
    ERRORS_DAYS: int = 14  # 5.4: «за 2 недели»
    OLD_TOPIC_DAYS: int = 21  # 5.4, выбор билдера: «давняя тема»
    NUEVAS_MAX: int = 10  # 5.6, план карточек: новых карточек в день не больше, даже если бюджет минут позволяет
    NEW_FORMAS_PER_DAY: int = 4  # разбор глаголов 2026-12-14: из NUEVAS_MAX не больше стольких форм глаголов в день
    PROD_ABRE_S: float = 7.0  # план карточек: карточка RU-ES открывается, когда стабильность узнавания не меньше, дней
    SEG_POR_TARJETA: float = 12.0  # план карточек: секунд на карточку, пока в журнале нет времени ответа
    MS_MUESTRA: int = 200  # последних строк журнала с временем ответа для среднего
    MS_MAX: int = 60000  # время ответа в журнале не больше, мс: карточка, оставленная открытой, не съедает бюджет следующего дня
    PROD_ABRE_DIAS: int = 2  # и не меньше стольких дней с оценкой узнавания: одно «легко» в первый день RU-ES не открывает
    COSTE_NUEVA: int = 3  # новая карточка в бюджете минут стоит столько повторов: провалы и повторы первых дней
    VENTANA_DEBIL: int = 8  # последних оценок карточки для проверки на слабость
    DEBIL_MIN: int = 3  # меньше оценок - слабость не определяется
    DEBIL_P: float = 0.05  # вероятность стольких провалов при предсказанной вспоминаемости ниже - слабое слово
    SANGUIJUELA_P: float = 0.01  # ниже - пиявка
    RR_SIN: float = 0.9  # вспоминаемость строки журнала без rr (старые строки)
    MADURA_S: float = 21.0  # стабильность зрелой карточки, дней
    FORMAS_CLASE_MAX: int = 6  # форм за один вызов clase
    PALABRAS_DIA_AVISO: int = 25  # решение владельца 2026-12-13: больше стольких новых слов за день - предупреждение
    OPENING_CAP: int = 10  # 6.2
    SERVIDOR_INACTIVO_S: float = 1800.0  # план карточек: сервер панели выключается после стольких секунд без запросов
    SERVIDOR_SIN_PULSO_S: float = 600.0  # страница не присылала пульс столько секунд (закрыта без прощания) - выключение; фоновая вкладка и сон Mac задерживают пульс
    SERVIDOR_GRACIA_S: float = 10.0  # после прощания последней страницы: перезагрузка вкладки успевает прислать пульс
    SERVIDOR_TOKEN_S: float = 300.0  # одноразовая ссылка панели живет столько секунд: ученик успеет открыть ее руками
    SERVIDOR_ARRANQUE_S: float = 5.0  # tutor panel ждет запуска сервера
    SERVIDOR_LOCK_WAIT_S: float = 3.0  # полный цикл на 50k слов держит замок ~1.5 с; запись из панели ждет замок столько, дальше 503 и повтор страницей
    SERVIDOR_CUERPO_MAX: int = 64 * 1024  # байт в теле запроса к серверу панели
    ANKI_TIMEOUT_S: float = 3.0  # 5.6: «2-3 с»
    ANKI_HOOK_TIMEOUT_S: float = 1.0  # 5.5: короче 2-3 с
    CONTEXT_MAX: int = 9500  # 6.1: лимит хука около 10 000, правила выросли после аудитов методики и темпа и правила повтора в панели, сводка - строкой «Учебник»
    LOG_TAIL: int = 20  # 5.5, выбор билдера: строк log.txt в --diag
    UPDATE_CHECK_H: int = 24  # 7: как часто хук спрашивает GitHub о новой версии, ч
    UPDATE_TIMEOUT_S: float = 1.5  # 7: ожидание GitHub в хуке, с; вместе с Anki меньше лимита хука 5 с
    APERTURA_CANAL: str = "contexto"  # 6.2: опыт 9.3 (b) - systemMessage во вкладке Code не виден
    APERTURA_SOURCES: tuple[str, ...] = ("startup", "resume")  # 5.5: опыт 9.3 (k) - вчерашний чат открывается с resume
    REPETIDO_MIN: int = 10  # тот же урок после границы дня в это окно - повтор, а не новый урок, мин
    ANALISIS_DIAS: int = 30  # vocab analisis: окно удержания по умолчанию, дней
    ANALISIS_MIN: int = 10  # ответов в окне, меньше - удержание не называется («мало данных»)
    ANALISIS_TOP: int = 8  # слов в каждом списке vocab analisis
    SIN_MARCAR_MAX: int = 30  # слов в одном выводе vocab sin_marcar
    LAPSOS_DIFICIL: int = 3  # «Снова» после выученной карточки: столько раз и больше - слово трудное
    ANKI_MADURA_D: int = 21  # интервал, с которого Anki считает карточку зрелой: слово помнится хорошо
    REPASO_MAX: int = 10  # слов в каждой строке anki repaso
    NOTA_MAX: int = 800  # длина заметки о новой версии в хуке: записи всех пропущенных выпусков
    ANKI_URL: str = "http://127.0.0.1:8765/"  # AnkiConnect; порт меняется в его настройках
    REPORTE_FORM: str = "https://docs.google.com/forms/d/e/1FAIpQLSdWR2wdmaVQTN-YDY0t8Yrl7xAgC9_A4uvM-ui6J64O1T_peA/viewform"  # отзывы: адрес Google Form до «?» (…/viewform); пусто - отзыв только сохраняется
    REPORTE_CAMPOS: tuple[str, ...] = ("757829380", "540209053", "964071853", "248450758")  # номера entry.N из ссылки предзаполнения: что, ожидал, режим, версия
    REPORTE_QUE_MAX: int = 700  # кириллица в ссылке x6: оба поля вместе около 6 КБ адреса
    REPORTE_ESPERADO_MAX: int = 300


@dataclass
class Ctx:
    root: Path
    plugin: Path
    cfg: Config
    clock: Callable[[], datetime]
    tz: tzinfo
    anki: Any
    curriculum_path: Path
    out: TextIO
    cmd: str = "-"

    @property
    def tdir(self) -> Path:
        return self.root / DATA_DIR


def find_root(cwd: Path, env: Mapping[str, str]) -> Path:
    if env.get("TUTOR_DIR"):
        root = Path(env["TUTOR_DIR"])
        if not (root / DATA_DIR).is_dir():
            raise TutorError(INSTALL, "нет папки репетитора: открой Claude или Codex в папке занятий")
        return root
    for p in (cwd, *cwd.parents):
        if (p / DATA_DIR).is_dir():
            return p
    raise TutorError(INSTALL, "нет папки репетитора: открой Claude или Codex в папке занятий")


def _zone(name: str) -> tzinfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


class _Sistema(tzinfo):
    """Пояс системы с переходом на летнее время: в Windows нет базы zoneinfo, а правила знает сама система."""

    @staticmethod
    def _desfase(dt):
        try:
            return dt.astimezone().utcoffset()
        except (OSError, OverflowError, ValueError):   # Windows не переводит даты до 1970 года
            return datetime.now().astimezone().utcoffset()

    def utcoffset(self, dt):
        return self._desfase(dt.replace(tzinfo=None) if dt else datetime.now())

    def dst(self, _dt):
        return timedelta(0)

    def tzname(self, _dt):
        return "local"

    def fromutc(self, dt):
        return dt + self._desfase(dt.replace(tzinfo=timezone.utc))


def local_tz(env: Mapping[str, str]) -> tzinfo:
    # нужен пояс с правилами перехода: с текущим смещением летний момент, прочитанный зимой, попадет не в тот день
    z = _zone(env.get("TZ", "").removeprefix(":"))
    if z:
        return z
    try:
        link = os.readlink("/etc/localtime")
        if "zoneinfo/" in link:
            z = _zone(link.split("zoneinfo/", 1)[1])
            if z:
                return z
    except OSError:
        pass
    return _Sistema()


def make_ctx(cfg: Config, env: Mapping[str, str], cwd: Path) -> Ctx:
    from tutorlib.anki import Anki, http_transport  # здесь: anki тянет http.client и ssl, нужные не каждой команде
    plugin = Path(__file__).resolve().parents[2]
    return Ctx(root=find_root(cwd, env), plugin=plugin, cfg=cfg,
               clock=lambda: datetime.now(timezone.utc), tz=local_tz(env), anki=Anki(http_transport, cfg.ANKI_URL),
               curriculum_path=plugin / "curriculum/temas.json", out=sys.stdout)
