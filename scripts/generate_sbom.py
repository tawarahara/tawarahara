#!/usr/bin/env python3
"""プロジェクトの構成要素から CycloneDX 1.6 形式の SBOM を生成する。

対象: ベースイメージ、apt で追加する OS パッケージ、LLM モデル（派生元を含む）、開発用 Python パッケージ。
イメージ内部の OS パッケージまで含めた SBOM は、ビルド後に
`syft <イメージ名> -o cyclonedx-json` で別途生成する。

使用例: python3 scripts/generate_sbom.py -o sbom/sbom.cdx.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE_MODEL = {"name": "Qwen4-35B-A3B", "group": "Qwen", "license": "Apache-2.0",
              "url": "https://huggingface.co/Qwen/Qwen4-35B-A3B"}


def parse_dockerfile(text: str) -> dict:
    """Dockerfile からベースイメージとモデルのタグを取り出す。"""
    args = dict(re.findall(r"^ARG\s+(\w+)=(\S+)", text, re.M))
    m = re.search(r"^FROM\s+(\S+)", text, re.M)
    if not m:
        raise ValueError("Dockerfile に FROM がない")
    image = re.sub(r"\$\{(\w+)\}", lambda g: args.get(g.group(1), ""), m.group(1))
    name, _, tag = image.partition(":")
    model = re.search(r"OLLAMA_MODEL=(\S+)", text)
    if not model:
        raise ValueError("Dockerfile に OLLAMA_MODEL がない")
    apt = []
    for m2 in re.finditer(r"apt-get install((?:\s+-\S+)*)((?:\s+[a-z0-9][a-z0-9.+-]*)+)", text):
        apt += m2.group(2).split()
    return {"image": name, "tag": tag or "latest", "model": model.group(1), "apt": apt}


def parse_requirements(text: str) -> list[str]:
    names = []
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if line:
            names.append(re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0])
    return names


def installed_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def build_sbom(dockerfile: str, requirements: str, version: str = "0.1.0") -> dict:
    d = parse_dockerfile(dockerfile)
    model_name, _, model_tag = d["model"].partition(":")
    model_tag = model_tag or "latest"
    image_ref = f"pkg:docker/{d['image']}@{d['tag']}"
    model_ref = f"ollama:{model_name}:{model_tag}"
    base_ref = f"pkg:huggingface/{BASE_MODEL['group']}/{BASE_MODEL['name']}"

    components = [
        {"type": "container", "bom-ref": image_ref, "name": d["image"], "version": d["tag"],
         "purl": image_ref, "scope": "required",
         "externalReferences": [{"type": "distribution", "url": f"https://hub.docker.com/r/{d['image']}"}]},
        {"type": "machine-learning-model", "bom-ref": model_ref, "name": model_name, "version": model_tag,
         "scope": "required", "description": "Qwen4-35B-A3B の拒否応答を abliteration で抑制した派生モデル（起動時に取得）",
         "externalReferences": [{"type": "distribution", "url": f"https://ollama.com/{model_name}"}],
         "pedigree": {"ancestors": [
             {"type": "machine-learning-model", "bom-ref": base_ref, "group": BASE_MODEL["group"],
              "name": BASE_MODEL["name"], "purl": base_ref,
              "licenses": [{"license": {"id": BASE_MODEL["license"]}}],
              "externalReferences": [{"type": "website", "url": BASE_MODEL["url"]}]}]}},
    ]
    apt_refs = []
    for name in d["apt"]:
        ref = f"pkg:deb/ubuntu/{name}"
        components.append({"type": "library", "bom-ref": ref, "name": name, "purl": ref, "scope": "required",
                           "description": "ビルド時に apt で追加する OS パッケージ（版はベースイメージの配布元に依存）"})
        apt_refs.append(ref)
    dev_refs = []
    for name in parse_requirements(requirements):
        ver = installed_version(name)
        ref = f"pkg:pypi/{name.lower()}" + (f"@{ver}" if ver else "")
        comp = {"type": "library", "bom-ref": ref, "name": name, "purl": ref, "scope": "excluded",
                "description": "テスト実行時のみ使用（イメージには含まれない）"}
        if ver:
            comp["version"] = ver
        components.append(comp)
        dev_refs.append(ref)

    app_ref = "pkg:generic/qwen4-ollama@" + version
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": {"components": [{"type": "application", "name": "generate_sbom.py", "version": version}]},
            "component": {"type": "application", "bom-ref": app_ref, "name": "qwen4-ollama", "version": version},
        },
        "components": components,
        "dependencies": [
            {"ref": app_ref, "dependsOn": [image_ref, model_ref, *apt_refs]},
            {"ref": image_ref, "dependsOn": []},
            {"ref": model_ref, "dependsOn": []},
            *({"ref": r, "dependsOn": []} for r in apt_refs + dev_refs),
        ],
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="CycloneDX SBOM を生成")
    p.add_argument("-o", "--output", default=str(ROOT / "sbom" / "sbom.cdx.json"))
    args = p.parse_args(argv)
    sbom = build_sbom((ROOT / "Dockerfile").read_text(), (ROOT / "requirements-dev.txt").read_text())
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(sbom, ensure_ascii=False, indent=2) + "\n")
    print(f"{out} ({len(sbom['components'])} components)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
