"""pyproject.toml から CycloneDX 1.5 (JSON) 形式の SBOM を生成する。

使い方:  python tools/gen_sbom.py [出力先]   (既定: sbom/sbom.cdx.json)

必須依存は標準ライブラリのみのため、任意依存(extras)を scope=optional として載せる。
バージョンは実行環境にインストール済みならその値、未インストールなら
pyproject.toml の指定範囲を property に記録する。
"""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
import uuid
from datetime import datetime, timezone
from importlib import metadata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _split(req: str) -> tuple[str, str]:
    m = re.match(r"^\s*([A-Za-z0-9_.\-]+)\s*(.*)$", req)
    return m.group(1), m.group(2).strip()


def build(pyproject_path: str = os.path.join(ROOT, "pyproject.toml")) -> dict:
    with open(pyproject_path, "rb") as f:
        project = tomllib.load(f)["project"]
    name, version = project["name"], project["version"]
    root_ref = f"pkg:pypi/{name}@{version}"

    components, refs = [], []
    groups = {"required": project.get("dependencies", [])}
    groups.update(project.get("optional-dependencies", {}))
    for group, reqs in groups.items():
        for req in reqs:
            dep, spec = _split(req)
            try:
                installed = metadata.version(dep)
            except metadata.PackageNotFoundError:
                installed = None
            purl = f"pkg:pypi/{dep.lower()}" + (f"@{installed}" if installed else "")
            comp = {
                "type": "library",
                "bom-ref": purl,
                "name": dep,
                "purl": purl,
                "scope": "required" if group == "required" else "optional",
                "properties": [
                    {"name": "kabu-reorder:group", "value": group},
                    {"name": "kabu-reorder:version-range", "value": spec or "*"},
                    {"name": "kabu-reorder:version-source",
                     "value": "installed" if installed else "unresolved"},
                ],
            }
            if installed:
                comp["version"] = installed
            components.append(comp)
            refs.append(purl)

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": [{"name": "tools/gen_sbom.py", "version": version}],
            "component": {
                "type": "application",
                "bom-ref": root_ref,
                "name": name,
                "version": version,
                "description": project.get("description", ""),
                "purl": root_ref,
                "licenses": [{"license": {"id": "MIT"}}],
                "properties": [
                    {"name": "kabu-reorder:requires-python",
                     "value": project.get("requires-python", "")},
                ],
            },
        },
        "components": components,
        "dependencies": [{"ref": root_ref, "dependsOn": refs}]
        + [{"ref": r, "dependsOn": []} for r in refs],
    }


def main(argv: list[str]) -> int:
    out = argv[1] if len(argv) > 1 else os.path.join(ROOT, "sbom", "sbom.cdx.json")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(build(), f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"SBOM を出力しました: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
