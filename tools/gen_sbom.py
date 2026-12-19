"""pyproject.toml から CycloneDX 1.5 (JSON) 形式の SBOM を生成する。

使い方:  python tools/gen_sbom.py [出力先]   (既定: sbom/sbom.cdx.json)

入力: pyproject.toml(プロジェクト名、バージョン、依存パッケージの一覧)
      実行環境にインストールされているパッケージの情報
出力: SBOM の JSON ファイル
終了コード: 常に 0(pyproject.toml が読めない場合などは例外で異常終了する)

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

# このリポジトリの最上位フォルダー(このファイルの 1 つ上)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _split(req: str) -> tuple[str, str]:
    """依存の指定をパッケージ名とバージョン範囲に分ける。

    入力: "backtrader>=1.9.78.123" のような文字列
    出力: ("backtrader", ">=1.9.78.123")。範囲の指定が無ければ 2 番目は空文字
    """
    m = re.match(r"^\s*([A-Za-z0-9_.\-]+)\s*(.*)$", req)
    return m.group(1), m.group(2).strip()


def build(pyproject_path: str = os.path.join(ROOT, "pyproject.toml")) -> dict:
    """SBOM の内容を辞書として組み立てる。

    入力: pyproject_path = pyproject.toml のパス
    出力: CycloneDX 1.5 の構造に従った辞書
    """
    with open(pyproject_path, "rb") as f:
        project = tomllib.load(f)["project"]   # pyproject.toml の [project] 部分
    name, version = project["name"], project["version"]
    root_ref = f"pkg:pypi/{name}@{version}"   # このプロジェクト自身を指す識別子(purl)

    components, refs = [], []   # components: 依存パッケージの一覧、refs: その識別子の一覧
    # groups: 区分名 → 依存の指定のリスト。"required" は必須依存、他は任意依存の名前
    groups = {"required": project.get("dependencies", [])}
    groups.update(project.get("optional-dependencies", {}))
    # 繰り返し: 区分ごと、その中の依存 1 件ごと。終了条件 = 全依存を処理し終える
    for group, reqs in groups.items():
        for req in reqs:
            dep, spec = _split(req)   # dep: パッケージ名、spec: バージョン範囲
            try:
                installed = metadata.version(dep)   # 実行環境に入っているバージョン
            # 分岐: 未インストール → バージョンは未解決(None)とする
            except metadata.PackageNotFoundError:
                installed = None
            # purl: パッケージの識別子。バージョンが分かるときだけ @バージョン を付ける
            purl = f"pkg:pypi/{dep.lower()}" + (f"@{installed}" if installed else "")
            comp = {
                "type": "library",
                "bom-ref": purl,
                "name": dep,
                "purl": purl,
                # 分岐: 必須依存 → required / 任意依存 → optional
                "scope": "required" if group == "required" else "optional",
                "properties": [
                    {"name": "kabu-reorder:group", "value": group},
                    {"name": "kabu-reorder:version-range", "value": spec or "*"},
                    {"name": "kabu-reorder:version-source",
                     "value": "installed" if installed else "unresolved"},
                ],
            }
            # 分岐: インストール済み → 実際のバージョンを記載する
            if installed:
                comp["version"] = installed
            components.append(comp)
            refs.append(purl)

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",   # 生成のたびに変わる一意の番号
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": [{"name": "tools/gen_sbom.py", "version": version}],
            # component: SBOM の対象であるこのプロジェクト自身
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
        # dependencies: プロジェクト → 各パッケージ の依存関係。
        # 各パッケージがさらに依存するものは調べていないため空にしている
        "dependencies": [{"ref": root_ref, "dependsOn": refs}]
        + [{"ref": r, "dependsOn": []} for r in refs],
    }


def main(argv: list[str]) -> int:
    """入力: argv = コマンドライン引数(argv[1] が出力先。省略可)。出力: 終了コード 0。"""
    # out: 出力先。分岐: 引数あり → その値 / なし → sbom/sbom.cdx.json
    out = argv[1] if len(argv) > 1 else os.path.join(ROOT, "sbom", "sbom.cdx.json")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(build(), f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"SBOM を出力しました: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
