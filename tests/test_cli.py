"""T-CLI: コマンドライン(模擬サーバーを相手にした通し試験)"""
from kabu_reorder.cli import main

from .mock_kabu_server import make_order


def _env(mock, tmp_path, **extra):
    env = {"KABU_API_PASSWORD": "test", "KABU_HOST": "127.0.0.1",
           "KABU_PORT": str(mock.port), "KABU_DB_PATH": str(tmp_path / "db.sqlite3")}
    env.update(extra)
    return env


def test_cli_01_scan_then_reorder_next_day(mock, tmp_path, capsys):
    env = _env(mock, tmp_path)
    mock.orders[1].append(make_order("EXP1", expire_day=20260105))
    assert main(["scan", "--today", "20260105", "--env-file", ""], env) == 0
    assert main(["reorder", "--today", "20260106", "--execute", "--env-file", ""], env) == 0
    assert len(mock.sent) == 1
    assert main(["list", "--env-file", ""], env) == 0
    out = capsys.readouterr().out
    assert "EXP1" in out and "sent" in out


def test_cli_02_run_is_dry_by_default(mock, tmp_path):
    env = _env(mock, tmp_path)
    mock.orders[1].append(make_order("EXP1", expire_day=20260105))
    assert main(["run", "--today", "20260106", "--env-file", ""], env) == 0
    assert mock.sent == []


def test_cli_03_run_execute_scans_and_sends(mock, tmp_path):
    env = _env(mock, tmp_path)
    mock.orders[1].append(make_order("EXP1", expire_day=20260105))
    assert main(["run", "--today", "20260106", "--execute", "--env-file", ""], env) == 0
    assert len(mock.sent) == 1


def test_cli_04_exit_1_when_order_fails(mock, tmp_path):
    env = _env(mock, tmp_path)
    mock.orders[1].append(make_order("EXP1", expire_day=20260105))
    mock.sendorder_error = (400, 4002001, "パラメータ不正")
    assert main(["run", "--today", "20260106", "--execute", "--env-file", ""], env) == 1


def test_cli_05_exit_2_on_config_or_auth_error(mock, tmp_path):
    assert main(["run", "--env-file", ""], {}) == 2
    env = _env(mock, tmp_path, KABU_API_PASSWORD="wrong")
    assert main(["run", "--today", "20260106", "--env-file", ""], env) == 2
    assert main(["run", "--today", "2026/01/06", "--env-file", ""], _env(mock, tmp_path)) == 2
