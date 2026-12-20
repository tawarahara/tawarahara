"""T-01〜T-12、T-28〜T-30: 起動スクリプト docker/entrypoint.sh"""
import signal

import pytest

MODEL = "huihui_ai/Qwen4-abliterated:latest"


def test_t01_normal_startup(ep):
    """T-01 正常起動: 取得→登録→ウォームアップ→準備完了"""
    ep.start()
    assert ep.wait_ready()
    calls = ep.calls()
    order = [calls.index(c) for c in ("ollama serve", f"ollama pull {MODEL}",
                                      f"ollama create qwen4-local -f {ep.modelfile}", "ollama run qwen4-local ")]
    assert order == sorted(order)
    assert ep.proc.poll() is None


@pytest.mark.parametrize("env", [
    {"NUM_CTX": "abc"}, {"NUM_CTX": "100"}, {"OLLAMA_MODEL": "bad model;rm"}, {"MODEL_ALIAS": "a/b"},
    {"REQUIRE_GPU": "yes"}, {"PULL_RETRIES": "0"}, {"SYSTEM_PROMPT": 'x"""y'},
])
def test_t02_invalid_config(ep, env):
    """T-02 設定不正: 終了コード 2、サーバーを起動しない"""
    rc, err = ep.run_to_exit(**env)
    assert rc == 2 and "ERROR" in err
    assert "ollama serve" not in ep.calls()


def test_t03_gpu_required(ep):
    """T-03 GPU なし + REQUIRE_GPU=1: 終了コード 3"""
    rc, _ = ep.run_to_exit(FAKE_GPU="")
    assert rc == 3
    assert "ollama serve" not in ep.calls()


def test_t04_gpu_optional(ep):
    """T-04 GPU なし + REQUIRE_GPU=0: 警告して続行"""
    ep.start(FAKE_GPU="", REQUIRE_GPU="0")
    assert ep.wait_ready()


def test_t05_low_vram_warning(ep):
    """T-05 VRAM 不足: 警告を出して続行"""
    ep.start(FAKE_GPU="NVIDIA RTX 4060, 8188")
    assert ep.wait_ready()
    ep.proc.send_signal(signal.SIGTERM)
    _, err = ep.proc.communicate(timeout=5)
    assert "WARN: VRAM 合計 8188" in err


def test_t06_server_start_failure(ep):
    """T-06 サーバーが即終了: 終了コード 4"""
    rc, _ = ep.run_to_exit(FAKE_SERVE_FAIL="1")
    assert rc == 4


def test_t07_server_ready_timeout(ep):
    """T-07 サーバー無応答: タイムアウトで終了コード 4"""
    rc, err = ep.run_to_exit(FAKE_NEVER_READY="1", READY_TIMEOUT="1")
    assert rc == 4 and "応答しない" in err


def test_t08_pull_retry_success(ep):
    """T-08 取得が 2 回失敗後に成功: 3 回試行して準備完了"""
    ep.start(FAKE_PULL_FAILS="2", PULL_RETRIES="3")
    assert ep.wait_ready()
    assert ep.calls().count(f"ollama pull {MODEL}") == 3


def test_t09_pull_failure(ep):
    """T-09 取得が上限まで失敗: 終了コード 5、登録しない"""
    rc, _ = ep.run_to_exit(FAKE_PULL_FAILS="99", PULL_RETRIES="2")
    assert rc == 5
    calls = ep.calls()
    assert calls.count(f"ollama pull {MODEL}") == 2
    assert not any(c.startswith("ollama create") for c in calls)


def test_t10_skip_pull_when_cached(ep):
    """T-10 取得済みモデル: pull を省略"""
    (ep.state / "models").mkdir()
    (ep.state / "models" / "huihui_ai_Qwen4-abliterated_latest").touch()
    ep.start()
    assert ep.wait_ready()
    assert not any(c.startswith("ollama pull") for c in ep.calls())


def test_t11_modelfile_and_create_failure(ep):
    """T-11 Modelfile の内容と、登録失敗時の終了コード 6"""
    ep.start(NUM_CTX="16384", SYSTEM_PROMPT="日本語で答える", WARMUP="0")
    assert ep.wait_ready()
    assert ep.modelfile.read_text() == f'FROM {MODEL}\nPARAMETER num_ctx 16384\nSYSTEM """日本語で答える"""\n'
    assert not any(c.startswith("ollama run") for c in ep.calls())
    ep.stop()
    rc, _ = ep.run_to_exit(FAKE_CREATE_FAIL="1")
    assert rc == 6


def test_t12_graceful_shutdown_and_warmup_failure(ep):
    """T-12 ウォームアップ失敗は続行、SIGTERM で終了コード 0・サーバー停止・準備完了ファイル削除"""
    ep.start(FAKE_RUN_FAIL="1")
    assert ep.wait_ready()
    ep.proc.send_signal(signal.SIGTERM)
    assert ep.proc.wait(timeout=5) == 0
    assert not ep.ready.exists()
    assert not (ep.state / "serving").exists()


KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeKeyForTest user@pc"


def test_t28_sshd_started_with_public_key(ep):
    """T-28 PUBLIC_KEY あり: 鍵を登録し、公開鍵認証のみの SSH サーバーを起動"""
    ep.start(PUBLIC_KEY=KEY)
    assert ep.wait_ready()
    auth = ep.home / ".ssh" / "authorized_keys"
    assert auth.read_text() == KEY + "\n"
    assert oct(auth.stat().st_mode & 0o777) == "0o600"
    assert oct((ep.home / ".ssh").stat().st_mode & 0o777) == "0o700"
    sshd = [c for c in ep.calls() if c.startswith("sshd ")]
    assert len(sshd) == 1 and "PasswordAuthentication=no" in sshd[0]


def test_t29_sshd_optional(ep):
    """T-29 PUBLIC_KEY なし: SSH サーバーを起動しない。鍵生成の失敗では止まらない"""
    ep.start()
    assert ep.wait_ready()
    assert not any(c.startswith(("sshd", "ssh-keygen")) for c in ep.calls())
    ep.stop()
    ep.start(PUBLIC_KEY=KEY, FAKE_KEYGEN_FAIL="1")
    assert ep.wait_ready()
    assert not any(c.startswith("sshd ") for c in ep.calls())


def test_t30_runpod_model_dir(ep):
    """T-30 RunPod: /workspace があればモデル保存先をその下にする。明示指定は優先"""
    ep.workspace.mkdir()
    ep.start(RUNPOD_POD_ID="abc123")
    assert ep.wait_ready()
    assert (ep.state / "models_dir").read_text().strip() == str(ep.workspace / "ollama")
    assert (ep.workspace / "ollama").is_dir()
    ep.stop()
    ep.start(RUNPOD_POD_ID="abc123", OLLAMA_MODELS="/custom")
    assert ep.wait_ready()
    assert (ep.state / "models_dir").read_text().strip() == "/custom"
    ep.stop()
    ep.start()
    assert ep.wait_ready()
    assert (ep.state / "models_dir").read_text().strip() == ""
