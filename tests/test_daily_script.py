import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from subprocess import PIPE

import pytest

from flowdash.lock import operation_lock

ROOT = Path(__file__).resolve().parents[1]


def _test_repo(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / "logs").mkdir()
    shutil.copy(ROOT / "scripts/daily_update.sh", tmp_path / "scripts")
    shutil.copytree(ROOT / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    fake = tmp_path / ".venv/bin/python"
    fake.write_text("""#!/usr/bin/env bash
if [[ "$1" == "-c" ]]; then
    exec "$TEST_PYTHON" -S "$@"
fi
if [[ "$1" == "-" ]]; then
    exit 0
fi
"$TEST_PYTHON" -S -c 'from pathlib import Path; import flowdash; assert Path(flowdash.__file__).resolve().is_relative_to(Path.cwd() / "src")' || exit 99
printf '%s\n' "$3" >> invocations.log
if [[ "$3" == "update" ]]; then
    exit "$TEST_UPDATE_RC"
fi
exit "$TEST_BUILD_RC"
""")
    fake.chmod(0o755)


def _run(tmp_path, update_rc=0, build_rc=0):
    env = {"PATH": os.defpath, "TEST_PYTHON": sys.executable,
           "TEST_UPDATE_RC": str(update_rc), "TEST_BUILD_RC": str(build_rc)}
    return subprocess.run([str(tmp_path / "scripts/daily_update.sh")], cwd="/", env=env,
                          stdout=PIPE, stderr=PIPE, check=False, timeout=8)


@pytest.mark.parametrize("update_rc, build_rc, expected_rc", [(0, 0, 0), (0, 3, 1), (7, 0, 1)])
def test_daily_finds_src_runs_both_commands_and_prunes_old_logs(tmp_path, update_rc, build_rc, expected_rc):
    _test_repo(tmp_path)
    old = tmp_path / "logs/2020-02-03.log"
    old.touch()
    long_ago = time.time() - 31 * 86400
    os.utime(old, (long_ago, long_ago))
    result = _run(tmp_path, update_rc, build_rc)
    assert result.returncode == expected_rc
    assert (tmp_path / "invocations.log").read_text().splitlines() == ["update", "build"]
    assert not old.exists()
    daily_log, = list((tmp_path / "logs").glob("*.log"))
    assert f"update={update_rc} build={build_rc}" in daily_log.read_text()


def test_daily_lock_blocks_before_subcommands(tmp_path):
    _test_repo(tmp_path)
    with operation_lock(tmp_path / "logs/daily_update.lock"):
        assert _run(tmp_path).returncode != 0
    assert not (tmp_path / "invocations.log").exists()
    daily_log, = list((tmp_path / "logs").glob("*.log"))
    assert "holds the lock" in daily_log.read_text()
