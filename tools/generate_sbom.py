#!/usr/bin/env python3
"""SBOM (CycloneDX 1.6 JSON) を sbom.cdx.json に生成する。

実行時の依存だけを載せるため、requirements.txt だけを入れた一時的な仮想環境を作り、
cyclonedx-py でその環境を走査する。Python パッケージではない Whisper モデルは
machine-learning-model コンポーネントとして追記する。

使用方法: python tools/generate_sbom.py   (cyclonedx-bom が入った環境で実行)
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "sbom.cdx.json"

MODEL_COMPONENT = {
    "type": "machine-learning-model",
    "bom-ref": "model:Systran/faster-whisper-large-v3",
    "group": "Systran",
    "name": "faster-whisper-large-v3",
    "version": "edaa852ec7e145841d8ffdb056a99866b5f0a478",
    "description": "OpenAI Whisper large-v3 を CTranslate2 形式に変換したモデル。初回実行時に取得される。",
    "licenses": [{"license": {"id": "MIT"}}],
    "externalReferences": [
        {"type": "distribution", "url": "https://huggingface.co/Systran/faster-whisper-large-v3"},
        {"type": "website", "url": "https://github.com/openai/whisper"},
    ],
}


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        venv = Path(tmp) / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        subprocess.run(
            [str(python), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")],
            check=True,
        )
        raw = subprocess.run(
            [sys.executable, "-m", "cyclonedx_py", "environment", str(python),
             "--output-format", "JSON", "--spec-version", "1.6", "--output-reproducible"],
            check=True, capture_output=True, text=True,
        ).stdout

    bom = json.loads(raw)
    bom["metadata"]["component"] = {
        "type": "application",
        "bom-ref": "transcribe-folder",
        "name": "transcribe-folder",
        "version": "1.0.0",
        "description": "フォルダ内の音声ファイルを一括で文字起こしするプログラム",
    }
    # 仮想環境に最初から入っている pip は実行時の依存ではないので除く
    bom["components"] = [c for c in bom["components"] if c["name"] != "pip"]
    bom["components"].append(MODEL_COMPONENT)
    for dep in bom.get("dependencies", []):
        dep["dependsOn"] = [d for d in dep.get("dependsOn", []) if not d.startswith("pip==")]
    bom["dependencies"] = [d for d in bom.get("dependencies", []) if not d["ref"].startswith("pip==")]
    direct = [c["bom-ref"] for c in bom["components"] if c["name"] == "faster-whisper"]
    bom["dependencies"].append(
        {"ref": "transcribe-folder", "dependsOn": direct + [MODEL_COMPONENT["bom-ref"]]}
    )

    OUTPUT.write_text(json.dumps(bom, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{OUTPUT.name}: {len(bom['components'])} コンポーネント")
    return 0


if __name__ == "__main__":
    sys.exit(main())
