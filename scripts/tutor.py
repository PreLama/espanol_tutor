# /// script
# requires-python = "==3.12.*"
# dependencies = ["fsrs==6.3.4", "pypdfium2==5.15.2; sys_platform != 'darwin'", "pillow==13.0.0; sys_platform != 'darwin'"]
# ///
# Made with love for everyone learning Spanish. Free and open. Made by Pretty Lama.
import contextlib
import os
import sys


def config():
    from tutorlib.ctx import Config
    return Config()


def main():
    # JSON estado --hook не зависит от локали процесса; сырой байт argv (суррогат) не должен ронять печать
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # clase/resultado по stdin: тоже не по локали
    if sys.argv[1:] == ["mcp"]:
        from tutorlib import mcp
        return mcp.servir()
    try:
        from tutorlib import cli
        cfg = config()
    except Exception:
        # код 1 обертка приняла бы за промах кеша uv и пошла бы в сеть (5.5)
        print("внутренняя ошибка репетитора: не загрузились его файлы. "
              "Запусти «Обновить репетитора» в папке занятий (код 13)")
        return 13
    return cli.main(sys.argv[1:], cfg)


if __name__ == "__main__":
    rc = 13
    try:
        rc = main()
    except BrokenPipeError:   # `tutor ... | true`: rc уже взят из main(); если сломалась сама main(), остается 13
        pass
    except Exception:
        with contextlib.suppress(Exception):
            print("внутренняя ошибка репетитора (код 13)")
    with contextlib.suppress(Exception):
        sys.stdout.flush()   # os._exit буфер не сбрасывает: без этого вывод в файл или канал пропал бы
    os._exit(rc)   # не 1 и не 120: их обертка приняла бы за промах кеша и повторила запись
