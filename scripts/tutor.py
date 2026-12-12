# /// script
# requires-python = "==3.12.*"
# dependencies = ["fsrs==6.3.4"]
# ///
# Made with love for everyone learning Spanish. Free and open. Made by Pretty Lama.
import os
import sys

LOCK_WAIT_S = 5  # 5.2: окно повторов замка, с
SNAPSHOT_EVERY_H = 6  # 5.2: снимок, если самый свежий старше, ч
SNAPSHOT_KEEP = 10  # 5.2: сколько снимков хранить
DAY_START_H = 4  # 5.2: граница дня, ч
FIELD_MAX = 200  # 5.2, выбор билдера: лимит текстового поля
RESUMEN_MAX = 3000  # 5.2, выбор билдера: лимит resumen_md
CLASE_MAX = 9000  # 5.5: весь JSON clase, чтобы вызов был короче 10 000 символов
SEARCH_LIMIT = 5  # выбор билдера: кандидатов tema buscar
PRACTICANDO_MIN = 2  # 5.3
DOMINADO_LAST = 5  # 5.3
DOMINADO_OK = 4  # 5.3
DOMINADO_DAYS = 2  # 5.3
DOMINADO_GAP_H = 168  # аудит методики: между первым и последним верным блоком не меньше недели, иначе «уверенно» не проверяет забывание
ROLLBACK_LAST = 3  # 5.3
ROLLBACK_FAIL = 2  # 5.3
LEVEL_MIN_CHECKED = 10  # 5.3
LEVEL_UP_PCT = 70  # 5.3, выбор билдера: порог предложения повышения, %
ERRORS_DAYS = 14  # 5.4: «за 2 недели»
OLD_TOPIC_DAYS = 21  # 5.4, выбор билдера: «давняя тема»
NEW_PER_DAY = 10  # 5.6
SESSION_MAX = 15  # 5.6
OPENING_CAP = 10  # 6.2
ANKI_TIMEOUT_S = 3  # 5.6: «2-3 с»
ANKI_HOOK_TIMEOUT_S = 1  # 5.5: короче 2-3 с
CONTEXT_MAX = 8300  # 6.1: лимит хука около 10 000, правила выросли после аудита методики
LOG_TAIL = 20  # 5.5, выбор билдера: строк log.txt в --diag
UPDATE_CHECK_H = 24  # 7: как часто хук спрашивает GitHub о новой версии, ч
UPDATE_TIMEOUT_S = 1.5  # 7: ожидание GitHub в хуке, с; вместе с Anki меньше лимита хука 5 с
APERTURA_CANAL = "contexto"  # 6.2: опыт 9.3 (b) - systemMessage во вкладке Code не виден
APERTURA_SOURCES = ("startup", "resume")  # 5.5: опыт 9.3 (k) - вчерашний чат открывается с resume


def config():
    from tutorlib.ctx import Config
    return Config(**{n: globals()[n] for n in Config.__dataclass_fields__})


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # JSON estado --hook не зависит от локали процесса
    try:
        from tutorlib import cli
        cfg = config()
    except Exception:
        # код 1 обертка приняла бы за промах кеша uv и пошла бы в сеть (5.5)
        print("внутренняя ошибка репетитора: не загрузились его файлы. "
              "Запусти «Обновить репетитора» в папке Espanol (код 13)")
        return 13
    return cli.main(sys.argv[1:], cfg)


if __name__ == "__main__":
    rc = 13
    try:
        rc = main()
        sys.stdout.flush()
    except BrokenPipeError:   # `tutor ... | true`: код main() остается
        pass
    except Exception:
        print("внутренняя ошибка репетитора (код 13)")
    os._exit(rc)   # не 1 и не 120: их обертка приняла бы за промах кеша и повторила запись
