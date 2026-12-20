"""T-19〜T-22: Dockerfile / docker-compose.yml / シェルスクリプトの静的検査"""
import shutil
import subprocess

import pytest
import yaml
from conftest import ROOT


def test_t19_dockerfile():
    """T-19 Dockerfile の必須要素"""
    text = (ROOT / "Dockerfile").read_text()
    assert "FROM ollama/ollama:${OLLAMA_IMAGE_TAG}" in text
    assert 'ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]' in text
    assert "HEALTHCHECK" in text and "EXPOSE 11434 22" in text
    assert "openssh-server" in text
    assert "OLLAMA_HOST=0.0.0.0:11434" in text
    for f in ("docker/entrypoint.sh", "docker/healthcheck.sh"):
        assert f"COPY --chmod=755 {f}" in text and (ROOT / f).exists()


def test_t20_compose():
    """T-20 compose: GPU 予約、ループバック限定の公開、モデル保存用ボリューム"""
    svc = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["ollama"]
    dev = svc["deploy"]["resources"]["reservations"]["devices"][0]
    assert dev["driver"] == "nvidia" and "gpu" in dev["capabilities"]
    assert all(p.startswith("127.0.0.1:") for p in svc["ports"])
    assert "ollama-models:/root/.ollama" in svc["volumes"]


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker がない")
def test_t21_compose_config():
    """T-21 docker compose config が成功する"""
    r = subprocess.run(["docker", "compose", "-f", str(ROOT / "docker-compose.yml"), "config", "-q"],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("script", ["docker/entrypoint.sh", "docker/healthcheck.sh",
                                    "tests/fakebin/ollama", "tests/fakebin/nvidia-smi",
                                    "tests/fakebin/sshd", "tests/fakebin/ssh-keygen"])
def test_t22_shell_syntax(script):
    """T-22 シェルスクリプトの構文"""
    assert subprocess.run(["bash", "-n", str(ROOT / script)]).returncode == 0
