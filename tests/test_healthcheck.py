"""T-13: docker/healthcheck.sh"""
import subprocess

from conftest import ROOT


def run(ep, ready, model):
    (ep.state / "models").mkdir(exist_ok=True)
    if ready:
        ep.ready.touch()
    if model:
        (ep.state / "models" / "qwen4-local").touch()
    return subprocess.run(["bash", str(ROOT / "docker" / "healthcheck.sh")], env=ep.env, capture_output=True).returncode


def test_t13_healthy(ep):
    assert run(ep, ready=True, model=True) == 0


def test_t13_not_ready(ep):
    assert run(ep, ready=False, model=True) == 1


def test_t13_model_missing(ep):
    assert run(ep, ready=True, model=False) == 1
