"""T-23〜T-24: SBOM 生成 scripts/generate_sbom.py"""
import json

import generate_sbom as g
from conftest import ROOT

DOCKERFILE = (ROOT / "Dockerfile").read_text()
REQS = (ROOT / "requirements-dev.txt").read_text()


def test_t23_build_sbom():
    """T-23 CycloneDX 1.6 の必須項目と構成要素"""
    assert g.parse_dockerfile(DOCKERFILE) == {
        "image": "ollama/ollama", "tag": "latest", "model": "huihui_ai/Qwen4-abliterated:latest",
        "apt": ["openssh-server"]}
    assert g.parse_requirements("a>=1\n# c\nB[x]==2 # d\n") == ["a", "B"]
    sbom = g.build_sbom(DOCKERFILE, REQS)
    assert sbom["bomFormat"] == "CycloneDX" and sbom["specVersion"] == "1.6"
    assert sbom["serialNumber"].startswith("urn:uuid:")
    types = {c["name"]: c["type"] for c in sbom["components"]}
    assert types["ollama/ollama"] == "container"
    assert types["huihui_ai/Qwen4-abliterated"] == "machine-learning-model"
    assert types["pytest"] == "library" and types["openssh-server"] == "library"
    refs = [c["bom-ref"] for c in sbom["components"]] + [sbom["metadata"]["component"]["bom-ref"]]
    assert len(refs) == len(set(refs))
    assert {d["ref"] for d in sbom["dependencies"]} == set(refs)


def test_t24_committed_sbom_is_current(tmp_path):
    """T-24 CLI が出力でき、リポジトリの SBOM が現在の構成と一致する"""
    out = tmp_path / "s.json"
    assert g.main(["-o", str(out)]) == 0
    new = json.loads(out.read_text())
    old = json.loads((ROOT / "sbom" / "sbom.cdx.json").read_text())
    key = lambda s: sorted((c["type"], c["name"]) for c in s["components"])
    assert key(new) == key(old)
    by = lambda s: {c["name"]: c.get("version") for c in s["components"] if c["scope"] == "required"}
    assert by(new) == by(old)
