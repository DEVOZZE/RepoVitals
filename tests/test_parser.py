"""Day 1 tests: package metadata and the CLI argument parser.

Tests for ``src.git_parser`` will be added here once it is implemented.
"""

import importlib
import re

import pytest

import src
from src.main import PROG, build_parser, main


def test_package_exposes_semantic_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", src.__version__)


@pytest.mark.parametrize("module", ["src.main", "src.git_parser", "src.analyzer"])
def test_core_modules_are_importable(module):
    assert importlib.import_module(module) is not None


def test_parser_uses_repovitals_program_name():
    assert build_parser().prog == PROG


def test_version_flag_prints_version_and_exits_cleanly(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"{PROG} {src.__version__}"


def test_no_arguments_prints_help_and_succeeds(capsys):
    assert main([]) == 0
    assert f"usage: {PROG}" in capsys.readouterr().out


def test_unknown_argument_exits_with_usage_error(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--not-a-real-flag"])
    assert exc.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err
