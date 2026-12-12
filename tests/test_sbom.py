"""T-SBM: SBOM 生成"""
import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    spec = importlib.util.spec_from_file_location(
        "gen_sbom", os.path.join(ROOT, "tools", "gen_sbom.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sbm_01_cyclonedx_structure():
    bom = _load().build()
    assert (bom["bomFormat"], bom["specVersion"]) == ("CycloneDX", "1.5")
    assert bom["metadata"]["component"]["name"] == "kabu-reorder"
    names = {c["name"] for c in bom["components"]}
    assert {"backtrader", "jpholiday", "pytest"} <= names
    refs = {c["bom-ref"] for c in bom["components"]}
    root = bom["dependencies"][0]
    assert root["ref"] == bom["metadata"]["component"]["bom-ref"]
    assert set(root["dependsOn"]) == refs


def test_sbm_02_main_writes_json(tmp_path):
    out = tmp_path / "sbom.json"
    assert _load().main(["gen_sbom.py", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["bomFormat"] == "CycloneDX"
