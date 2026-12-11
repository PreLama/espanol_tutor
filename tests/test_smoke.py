import sys
from importlib.metadata import version

from fsrs import Scheduler


def test_python_312():
    assert sys.version_info[:2] == (3, 12)


def test_fsrs_6_3_4():
    assert version("fsrs") == "6.3.4"


def test_scheduler_config():
    s = Scheduler(learning_steps=(), relearning_steps=(), enable_fuzzing=False)
    assert s.learning_steps == () and s.relearning_steps == ()
    assert s.enable_fuzzing is False
