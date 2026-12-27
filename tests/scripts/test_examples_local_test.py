"""The paths and imports used by examples/scripts/local_test.py exist."""

import importlib.util
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "examples" / "scripts" / "local_test.py"


def _recording_tester():
    spec = importlib.util.spec_from_file_location("local_test_example", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tester = module.LocalTester()
    commands: list[list[str]] = []
    tester.run_command = lambda cmd, check=True: commands.append(cmd)
    return module, tester, commands


def test_project_root_is_the_repository_root():
    _, tester, _ = _recording_tester()

    assert tester.project_root == REPO


def test_module_test_directories_exist():
    module, tester, commands = _recording_tester()

    assert tester.run_module_tests(module.parse_modules("all"))

    directories = [cmd[3] for cmd in commands]
    assert len(directories) == 7
    assert all((REPO / directory).is_dir() for directory in directories)


def test_syntax_check_target_and_imports():
    _, tester, commands = _recording_tester()

    assert tester.run_syntax_check()

    assert (REPO / commands[0][-1]).is_dir()
    for cmd in commands[1:]:
        subprocess.run([sys.executable, "-c", cmd[-1]], cwd=REPO, check=True, timeout=60)
