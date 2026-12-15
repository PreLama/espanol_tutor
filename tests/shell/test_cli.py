import re
import shutil
import subprocess
import sys

import pytest

from conftest import REPO
from fakes import shell_env
from tutorlib import cli
from tutorlib.codigos import TutorError


@pytest.fixture
def prueba(monkeypatch):  # синтетическая подкоманда
    cli.build_parser()  # модули команд импортированы до подмены: их register не перетрет ее
    seen = {}
    def handler(ctx, args, stdin):
        seen.update(cmd=ctx.cmd, stdin=stdin)
        if args.n == 1: raise ValueError(f"{args.texto} {stdin}")
        if args.n == 2: raise TutorError(11, "замок занят")
        print("ok", file=ctx.out); return 0
    def setup(sub):
        p = sub.add_parser("prueba"); p.add_argument("texto"); p.add_argument("--n", type=int)
        p.set_defaults(_func=handler, _stdin=lambda a: a.n != 3)
    monkeypatch.setitem(cli._SUBCOMMANDS, "prueba", setup)
    return seen
def test_handler_gets_stdin_and_cmd(run, prueba):
    assert run("prueba", "hola", stdin="datos") == (0, "ok\n") and prueba == {"cmd": "prueba", "stdin": "datos"}
@pytest.mark.parametrize("argv", [("nada",), ()])
def test_unknown_subcommand_lists_commands(run, prueba, ru_line, argv):
    code, out = run(*argv); assert code == 10 and "prueba" in ru_line(out, 10)
@pytest.mark.parametrize("argv", [("prueba",), ("prueba", "x", "--zzz"), ("prueba", "x", "--n", "abc"),
                                  ("prueba", "x", "y"), ("prueba", "x", "-h")])
def test_bad_call_shows_form(run, prueba, ru_line, argv):
    code, out = run(*argv); assert code == 10 and "tutor prueba [--n N] texto" in ru_line(out, 10)
def test_tutor_error_line(run, prueba):
    assert run("prueba", "x", "--n", "2") == (11, "замок занят (код 11)\n")
def test_exception_logged_without_data(run, prueba, tdir, capsys):  # 9.1 «Утечки»: имени и слова в логе нет
    assert run("prueba", "Zoraida Xilófono", "--n", "1", stdin="Zoraida dijo xilófono") == (
        13, "внутренняя ошибка репетитора (код 13)\n")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ prueba 13 ValueError test_cli\.py:\d+\n",
                        (tdir / ".tutor/log.txt").read_text())
    assert capsys.readouterr().err == ""  # без трассировки (5.5)
def test_broken_command_module(run, prueba, monkeypatch, tdir, ru_line):
    monkeypatch.setattr(cli, "COMMAND_MODULES", cli.COMMAND_MODULES + ("tutorlib.no_existe",))
    code, out = run("prueba", "x"); assert code == 13 and ru_line(out, 13)
    assert " prueba 13 ModuleNotFoundError " in (tdir / ".tutor/log.txt").read_text()
def test_stdin_only_by_flag(run, prueba):  # _stdin задан, но для --n 3 ложен
    assert run("prueba", "x", "--n", "3", stdin="datos") == (0, "ok\n") and prueba["stdin"] is None
def test_estado_exception_logged(run, monkeypatch, tdir):  # estado без _stdin: обработчик получает None
    cli.build_parser()  # модули команд импортированы до подмены
    seen = []
    def boom(ctx, args, stdin): seen.append(stdin); 1 / 0
    monkeypatch.setitem(cli._SUBCOMMANDS, "estado", lambda sub: sub.add_parser("estado").set_defaults(_func=boom))
    assert run("estado")[0] == 13 and seen == [None] and " estado 13 ZeroDivisionError " in (tdir / ".tutor/log.txt").read_text()
def test_no_folder_is_12(cfg, prueba, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path); monkeypatch.delenv("TUTOR_DIR", raising=False)
    assert cli.main(["prueba", "x"], cfg) == 12
    assert capsys.readouterr().out == "нет папки репетитора: открой Claude или Codex в папке занятий (код 12)\n"
@pytest.mark.parametrize("broken, code", [(None, 10), ("import modulo_que_no_existe\n", 13), ("def (\n", 13)])
def test_tutor_py_import_failure(tmp_path, broken, code):  # без uv: интерпретатор тестов
    shutil.copytree(REPO / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    if broken: (tmp_path / "scripts/tutorlib/codigos.py").write_text(broken)
    p = subprocess.run([sys.executable, str(tmp_path / "scripts/tutor.py"), "nada"],
                       cwd=tmp_path, env=shell_env(tmp_path), capture_output=True, text=True)
    assert (p.returncode, p.stderr, p.stdout.count("\n")) == (code, "", 1) and p.stdout.endswith(f"(код {code})\n")

def test_empty_argv_own_message(run, prueba, ru_line):
    code, out = run(); assert code == 10 and "не указана команда" in ru_line(out, 10)
def test_log_failure_branches(tdir, tmp_path):
    from tutorlib import codigos
    e = ValueError("секрет")
    codigos.log_failure(None, "x", 13, e); codigos.log_failure(tmp_path, "x", 13, e)  # нет папки: тихо
    (tdir / ".tutor/log.txt").mkdir()   # OSError при записи глотается
    codigos.log_failure(tdir, "x", 13, e)
    (tdir / ".tutor/log.txt").rmdir()
    log = tdir / ".tutor/log.txt"; log.write_text("старая строка\n" * 30000, encoding="utf-8")
    codigos.log_failure(tdir, "x", 13, e)   # больше LOG_MAX: остается хвост
    txt = log.read_text(encoding="utf-8")
    assert len(txt.encode("utf-8")) < codigos.LOG_MAX and txt.startswith("старая строка\n") and " x 13 ValueError " in txt
    assert "секрет" not in txt
def test_factory_failure_still_prints(cfg, capsys):
    def factory(): raise RuntimeError("нет")
    assert cli.main(["nada"], cfg, ctx_factory=factory) == 10   # TutorError команды: фабрика не нужна
    cli.build_parser()
    assert cli.main(["estado"], cfg, ctx_factory=factory) == 13   # сбой фабрики: root=None, лог пропущен
    assert capsys.readouterr().out.endswith("внутренняя ошибка репетитора (код 13)\n")
def _tutor_copy(tmp_path, cli_src=None):
    shutil.copytree(REPO / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    if cli_src: (tmp_path / "scripts/tutorlib/cli.py").write_text(cli_src)
    return [sys.executable, str(tmp_path / "scripts/tutor.py")]
def test_main_block_generic_exception_is_13(tmp_path):
    cmd = _tutor_copy(tmp_path, "def main(argv, cfg):\n    raise RuntimeError('x')\n")
    p = subprocess.run(cmd, cwd=tmp_path, env=shell_env(tmp_path), capture_output=True, text=True)
    assert (p.returncode, p.stdout, p.stderr) == (13, "внутренняя ошибка репетитора (код 13)\n", "")
def test_main_block_broken_pipe_keeps_code(tmp_path):
    cmd = _tutor_copy(tmp_path)
    proc = subprocess.Popen(cmd + ["nada"], cwd=tmp_path, env=shell_env(tmp_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdout.close()   # читателя нет: flush в os._exit-ветке ловит BrokenPipe
    assert proc.wait(timeout=30) == 10 and proc.stderr.read() == b""
    proc.stderr.close()
def test_surrogate_argv_printed_escaped(tmp_path):   # сырой байт argv не роняет печать и вывод доходит до файла
    cmd = _tutor_copy(tmp_path)
    p = subprocess.run(cmd + ["resultado", "\udcff", "ok"], cwd=tmp_path, env=shell_env(tmp_path), capture_output=True)
    assert p.returncode in (10, 12) and p.stdout and b"\\udcff" not in p.stderr
