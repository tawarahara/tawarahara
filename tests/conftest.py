import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "client"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

GPU_48G = "NVIDIA L40S, 46068"


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: 実サーバー（OLLAMA_BASE_URL）が必要なテスト")


class Entrypoint:
    """偽の ollama / nvidia-smi を PATH に置いて entrypoint.sh を実行する。"""

    def __init__(self, tmp_path):
        self.state = tmp_path / "state"
        self.state.mkdir()
        self.log = tmp_path / "calls.log"
        self.ready = tmp_path / "ready"
        self.modelfile = tmp_path / "Modelfile"
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.workspace = tmp_path / "workspace"
        self.env = {
            "PATH": f"{ROOT / 'tests' / 'fakebin'}:{os.environ['PATH']}",
            "FAKE_LOG": str(self.log), "FAKE_STATE_DIR": str(self.state), "FAKE_GPU": GPU_48G,
            "READY_FILE": str(self.ready), "MODELFILE_PATH": str(self.modelfile),
            "READY_INTERVAL": "0.05", "READY_TIMEOUT": "2", "PULL_BACKOFF_SEC": "0",
            "HOME": str(self.home), "WORKSPACE_DIR": str(self.workspace),
            "SSHD_BIN": str(ROOT / "tests" / "fakebin" / "sshd"),
        }
        self.proc = None

    def start(self, **env):
        self.proc = subprocess.Popen(
            ["bash", str(ROOT / "docker" / "entrypoint.sh")],
            env={**self.env, **env}, stderr=subprocess.PIPE, text=True)
        return self.proc

    def run_to_exit(self, timeout=15, **env):
        p = self.start(**env)
        _, err = p.communicate(timeout=timeout)
        return p.returncode, err

    def wait_ready(self, timeout=10):
        import time
        end = time.time() + timeout
        while time.time() < end:
            if self.ready.exists():
                return True
            if self.proc.poll() is not None:
                return False
            time.sleep(0.05)
        return False

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        subprocess.run(["pkill", "-f", str(self.state)], check=False)


@pytest.fixture
def ep(tmp_path):
    e = Entrypoint(tmp_path)
    yield e
    e.stop()


@pytest.fixture
def mock_ollama():
    from mock_ollama import MockOllama
    m = MockOllama()
    yield m
    m.close()
