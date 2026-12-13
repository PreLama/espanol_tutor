import sys
from importlib.metadata import version


def test_python_312():
    assert sys.version_info[:2] == (3, 12)


def test_fsrs_6_3_4():
    assert version("fsrs") == "6.3.4"
