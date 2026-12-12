"""処理フローチャート(docs/flowchart.html)を生成する。

使い方:  python tools/gen_flowchart.py [--fragment 出力先]
  --fragment を付けると <html>/<body> タグなしの本文だけを別ファイルに出力する。
"""

from __future__ import annotations

import os
import sys
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CX, W = 250, 330            # 主列の中心と幅
SIDE_X, SIDE_W = 500, 250   # 分岐先の箱
RAIL_X = 790                # 繰り返し終端へ戻る線
GAP = 30

# (種類, 見出し, 補足, 分岐先(種類, 見出し, 補足, 分岐ラベル, 直進ラベル))
STEPS = [
    ("term", "開始", "", None),
    ("proc", "設定を読み込む", ".env / 環境変数", None),
    ("dec", "設定は正しいか", "", ("term", "終了(コード 2)", "", "いいえ", "はい")),
    ("proc", "POST /token", "APIパスワードでトークンを取得", None),
    ("dec", "認証できたか", "", ("term", "終了(コード 2)", "", "いいえ", "はい")),
    ("phase", "検出(scan)", "", None),
    ("proc", "GET /orders", "現物 product=1・信用 product=2(details=true)", None),
    ("loop_start", "注文ごとに繰り返す", "", None),
    ("dec", "期限切れか", "State=5・RecType=3・残数量あり", ("side", "次の注文へ", "", "いいえ", "はい")),
    ("dec", "記録済みか", "元注文IDで照合", ("side", "次の注文へ", "二重登録しない", "はい", "いいえ")),
    ("dec", "再発注できるか", "ザラバ指値・発注済み・上限回数内",
     ("side", "「対象外」として記録", "理由を保存", "いいえ", "はい")),
    ("proc", "「再発注待ち」として記録", "SQLite(元注文IDが主キー)", None),
    ("loop_end", "繰り返し終わり", "", None),
    ("phase", "再発注(reorder)", "", None),
    ("dec", "今日は取引所営業日か", "", ("term", "終了(コード 0)", "", "いいえ", "はい")),
    ("loop_start", "再発注待ちごとに繰り返す", "", None),
    ("dec", "有効期限の翌日以降か", "", ("side", "待機", "次回の実行で再判定", "いいえ", "はい")),
    ("dec", "経過日数は上限以内か", "既定 7 日",
     ("side", "「対象外」として記録", "", "いいえ", "はい")),
    ("dec", "--execute の指定ありか", "", ("side", "発注内容をログ出力", "ドライラン(送信しない)", "いいえ", "はい")),
    ("proc", "状態を「送信中」に更新", "異常終了時の二重発注を防ぐ", None),
    ("proc", "POST /sendorder", "残数量・元の価格で発注", None),
    ("dec", "受け付けられたか", "", ("side", "「失敗」として記録", "自動では再送しない", "いいえ", "はい")),
    ("proc", "「再発注済み」として記録", "新しい注文IDを保存", None),
    ("loop_end", "繰り返し終わり", "", None),
    ("term", "終了", "失敗あり=コード 1 / なし=コード 0", None),
]

HEIGHT = {"term": 40, "proc": 50, "dec": 78, "loop_start": 40, "loop_end": 40, "phase": 30}


def _text(x, y, title, sub, cls=""):
    if sub:
        return (f'<text x="{x}" y="{y - 7}" class="t {cls}">{escape(title)}</text>'
                f'<text x="{x}" y="{y + 11}" class="s">{escape(sub)}</text>')
    return f'<text x="{x}" y="{y + 1}" class="t {cls}">{escape(title)}</text>'


def _shape(kind, cx, cy, w, h):
    x, y = cx - w / 2, cy - h / 2
    if kind == "term":
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}" class="n term"/>'
    if kind == "dec":
        return (f'<polygon points="{cx},{y} {x + w},{cy} {cx},{y + h} {x},{cy}" class="n dec"/>')
    if kind == "loop_start":
        return (f'<polygon points="{x + 16},{y} {x + w - 16},{y} {x + w},{y + 14} {x + w},{y + h} '
                f'{x},{y + h} {x},{y + 14}" class="n loop"/>')
    if kind == "loop_end":
        return (f'<polygon points="{x},{y} {x + w},{y} {x + w},{y + h - 14} {x + w - 16},{y + h} '
                f'{x + 16},{y + h} {x},{y + h - 14}" class="n loop"/>')
    cls = "side" if kind == "side" else "proc"
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" class="n {cls}"/>'


def svg() -> str:
    out, y = [], 16
    placed = []
    for kind, title, sub, branch in STEPS:
        h = HEIGHT[kind]
        placed.append((kind, title, sub, branch, y + h / 2, h))
        y += h + GAP
    total_h = y - GAP + 16

    # 繰り返し終端の位置(分岐先から戻る線の行き先)
    loop_end_y = {}
    pending = []
    for i, (kind, *_rest, cy, h) in enumerate(placed):
        if kind == "loop_start":
            pending.append(i)
        elif kind == "loop_end":
            loop_end_y[pending.pop()] = cy
    current_loop, loop_of = None, {}
    for i, (kind, *_r) in enumerate(placed):
        if kind == "loop_start":
            current_loop = i
        elif kind == "loop_end":
            current_loop = None
        loop_of[i] = current_loop

    for i, (kind, title, sub, branch, cy, h) in enumerate(placed):
        if kind == "phase":
            out.append(f'<line x1="20" y1="{cy}" x2="{RAIL_X + 20}" y2="{cy}" class="rule"/>')
            out.append(f'<rect x="{CX - 80}" y="{cy - 13}" width="160" height="26" rx="13" class="phase"/>')
            out.append(f'<text x="{CX}" y="{cy + 1}" class="t ph">{escape(title)}</text>')
        else:
            out.append(_shape(kind, CX, cy, W, h))
            out.append(_text(CX, cy, title, sub))
        # 次の手順への矢印
        if i + 1 < len(placed):
            ny, nh = placed[i + 1][4], placed[i + 1][5]
            out.append(f'<line x1="{CX}" y1="{cy + h / 2}" x2="{CX}" y2="{ny - nh / 2 - 2}" '
                       f'class="e" marker-end="url(#a)"/>')
        if branch:
            bkind, btitle, bsub, blabel, slabel = branch
            bh = 46 if bsub else 38
            bcx = SIDE_X + SIDE_W / 2
            out.append(f'<line x1="{CX + W / 2}" y1="{cy}" x2="{SIDE_X - 2}" y2="{cy}" '
                       f'class="e" marker-end="url(#a)"/>')
            out.append(f'<text x="{CX + W / 2 + 8}" y="{cy - 9}" class="l">{escape(blabel)}</text>')
            out.append(f'<text x="{CX + 10}" y="{cy + h / 2 + 15}" class="l">{escape(slabel)}</text>')
            out.append(_shape(bkind, bcx, cy, SIDE_W, bh))
            out.append(_text(bcx, cy, btitle, bsub))
            if bkind == "side":
                ey = loop_end_y[loop_of[i]]
                out.append(f'<polyline points="{SIDE_X + SIDE_W},{cy} {RAIL_X},{cy} {RAIL_X},{ey} '
                           f'{CX + W / 2 + 2},{ey}" class="e" marker-end="url(#a)"/>')

    return (f'<svg viewBox="0 0 {RAIL_X + 40} {total_h}" width="{RAIL_X + 40}" height="{total_h}" '
            f'role="img" aria-label="期限切れ注文の再発注フローチャート">'
            '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="ah"/>'
            '</marker></defs>' + "".join(out) + "</svg>")


STYLE = """
/* レイアウト: 1列の文書。上に概要、中央に横スクロール可能な図、下に凡例と状態表 */
:root {
  --bg: #f6f8fa; --surface: #ffffff; --fg: #17212b; --muted: #5b6775; --line: #5f6f80;
  --border: #cfd7df; --accent: #0b6e7c; --accent-soft: #dff1f3;
  --dec: #fff4d6; --dec-line: #a87400; --term: #e6ebf0; --side: #f1eef9; --side-line: #6c5aa8;
  --font: "Hiragino Sans", "Yu Gothic UI", "Meiryo", "Noto Sans JP", system-ui, sans-serif;
  --mono: ui-monospace, "SFMono-Regular", Consolas, monospace;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #12171c; --surface: #1a2128; --fg: #e6ebf0; --muted: #9aa7b4; --line: #9aa7b4;
    --border: #33404c; --accent: #5cc4d1; --accent-soft: #123a40;
    --dec: #3b3115; --dec-line: #e0b24a; --term: #2a333c; --side: #2b2740; --side-line: #a99be0;
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #12171c; --surface: #1a2128; --fg: #e6ebf0; --muted: #9aa7b4; --line: #9aa7b4;
  --border: #33404c; --accent: #5cc4d1; --accent-soft: #123a40;
  --dec: #3b3115; --dec-line: #e0b24a; --term: #2a333c; --side: #2b2740; --side-line: #a99be0;
  color-scheme: dark;
}
body { margin: 0; background: var(--bg); color: var(--fg); font-family: var(--font);
  font-size: 15px; line-height: 1.7; }
.wrap { max-width: 900px; margin: 0 auto; padding-block: 28px 48px;
  padding-left: max(16px, env(safe-area-inset-left, 0px));
  padding-right: max(16px, env(safe-area-inset-right, 0px));
  display: flex; flex-direction: column; gap: 24px; }
h1 { font-size: 24px; line-height: 1.35; margin: 0; text-wrap: balance; }
h2 { font-size: 17px; margin: 0 0 8px; }
p { margin: 0; max-width: 46em; }
.lead { color: var(--muted); }
code { font-family: var(--mono); font-size: 0.92em; background: var(--accent-soft);
  padding: 1px 5px; border-radius: 4px; }
.chart { background: var(--surface); border: 1px solid var(--border); border-radius: 8px;
  overflow-x: auto; padding: 8px; }
.chart svg { display: block; margin: 0 auto; max-width: none; }
.n { stroke-width: 1.5; }
.proc { fill: var(--surface); stroke: var(--line); }
.term { fill: var(--term); stroke: var(--line); }
.dec { fill: var(--dec); stroke: var(--dec-line); }
.loop { fill: var(--accent-soft); stroke: var(--accent); }
.side { fill: var(--side); stroke: var(--side-line); }
.phase { fill: var(--accent); }
.rule { stroke: var(--border); stroke-width: 1; stroke-dasharray: 4 4; }
.e { stroke: var(--line); stroke-width: 1.5; fill: none; }
.ah { fill: var(--line); }
.t { fill: var(--fg); font-size: 13.5px; font-weight: 600; text-anchor: middle;
  dominant-baseline: middle; font-family: var(--font); }
.ph { fill: var(--bg); }
.s { fill: var(--muted); font-size: 11px; text-anchor: middle; dominant-baseline: middle;
  font-family: var(--font); }
.l { fill: var(--muted); font-size: 11.5px; font-family: var(--font); }
.legend { display: flex; flex-wrap: wrap; gap: 8px 20px; list-style: none; padding: 0; margin: 0;
  font-size: 13px; color: var(--muted); }
.legend li { display: flex; align-items: center; gap: 8px; }
.sw { width: 26px; height: 16px; border: 1.5px solid var(--line); background: var(--surface);
  border-radius: 3px; flex: none; }
.sw.term { border-radius: 8px; background: var(--term); }
.sw.dec { background: var(--dec); border-color: var(--dec-line); transform: skewX(-20deg); }
.sw.loop { background: var(--accent-soft); border-color: var(--accent); }
.sw.side { background: var(--side); border-color: var(--side-line); }
.tbl { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border);
  vertical-align: top; }
th { color: var(--muted); font-weight: 600; white-space: nowrap; }
"""

BODY = """
<div class="wrap">
  <header>
    <h1>期限切れ注文の再発注フロー</h1>
    <p class="lead"><code>python -m kabu_reorder run</code> の処理順。<code>scan</code> は前半、
    <code>reorder</code> は後半だけを実行する。</p>
  </header>

  <section>
    <div class="chart">__SVG__</div>
  </section>

  <section>
    <ul class="legend">
      <li><span class="sw term"></span>開始・終了</li>
      <li><span class="sw"></span>処理</li>
      <li><span class="sw dec"></span>判断</li>
      <li><span class="sw loop"></span>繰り返しの始まり・終わり</li>
      <li><span class="sw side"></span>分岐先(繰り返しの終わりへ進む)</li>
    </ul>
  </section>

  <section>
    <h2>記録の状態</h2>
    <div class="tbl"><table>
      <tr><th>状態</th><th>意味</th><th>次回実行時の扱い</th></tr>
      <tr><td><code>pending</code></td><td>再発注待ち</td><td>有効期限の翌日以降の営業日に発注する</td></tr>
      <tr><td><code>sending</code></td><td>送信を開始したが結果が未確定</td><td>再送しない。注文照会で確認する</td></tr>
      <tr><td><code>sent</code></td><td>再発注済み。新しい注文IDを保存</td><td>何もしない</td></tr>
      <tr><td><code>failed</code></td><td>発注がエラーになった</td><td>再送しない。理由を確認する</td></tr>
      <tr><td><code>skipped</code></td><td>自動再発注の対象外。理由を保存</td><td>何もしない</td></tr>
    </table></div>
  </section>

  <section>
    <h2>図にない制限</h2>
    <p>1回の実行で送信する件数には上限がある(既定 20 件)。超えた分は <code>pending</code> のまま次回に持ち越す。</p>
  </section>
</div>
"""

HEAD = ('<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        '<title>再発注フローチャート</title>\n'
        '<meta name="claude:viewport-fit-sides" content="cover">\n'
        '<meta name="claude:search" content="kabuステーションAPIで期限切れになった株式注文を翌営業日に再発注する'
        'プログラムの処理フローチャート。設定読み込み、認証、期限切れ注文の検出、再発注、記録の状態を示す。">\n')


def fragment() -> str:
    head = "\n".join(l for l in HEAD.splitlines() if "charset" not in l and "viewport\"" not in l)
    return f"{head}\n<style>{STYLE}</style>\n{BODY.replace('__SVG__', svg())}"


def document() -> str:
    return (f'<!doctype html>\n<html lang="ja">\n<head>\n{HEAD}<style>{STYLE}</style>\n</head>\n'
            f'<body>{BODY.replace("__SVG__", svg())}</body>\n</html>\n')


def main(argv: list[str]) -> int:
    out = os.path.join(ROOT, "docs", "flowchart.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(document())
    print(f"出力しました: {out}")
    if "--fragment" in argv:
        path = argv[argv.index("--fragment") + 1]
        with open(path, "w", encoding="utf-8") as f:
            f.write(fragment())
        print(f"出力しました: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
