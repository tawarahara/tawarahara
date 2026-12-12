#!/usr/bin/env python3
"""指定フォルダ内の音声ファイルをすべて文字起こしする。

音声認識には faster-whisper (CTranslate2 版 Whisper) を使い、
既定モデルは OpenAI Whisper large-v3 とする。

使用例:
    python transcribe_folder.py ./recordings
    python transcribe_folder.py ./recordings -o ./out --language ja --recursive
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

logger = logging.getLogger("transcribe_folder")

# ボイスレコーダが出力する主な形式。デコードは faster-whisper 同梱の PyAV (FFmpeg) が行う。
AUDIO_EXTENSIONS = frozenset(
    {
        ".wav", ".mp3", ".m4a", ".wma", ".aac", ".flac", ".ogg", ".opus",
        ".amr", ".3gp", ".aif", ".aiff", ".mp4", ".webm",
    }
)
OUTPUT_FORMATS = ("txt", "srt", "json")
DEFAULT_MODEL = "large-v3"

EXIT_OK = 0
EXIT_PARTIAL_FAILURE = 1
EXIT_USAGE = 2
EXIT_MODEL_ERROR = 3


@dataclass
class Segment:
    """発話区間 1 件。時刻は秒。"""

    start: float
    end: float
    text: str


@dataclass
class Transcript:
    """音声ファイル 1 件分の文字起こし結果。"""

    source: str
    language: str
    language_probability: float
    duration: float
    model: str
    segments: list[Segment] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(s.text for s in self.segments)


@dataclass
class Summary:
    """フォルダ処理全体の結果。"""

    succeeded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return len(self.succeeded) + len(self.skipped) + len(self.failed)


# --------------------------------------------------------------------------
# 機能 1: 音声ファイルの探索
# --------------------------------------------------------------------------
def find_audio_files(
    folder: Path,
    recursive: bool = False,
    extensions: Iterable[str] = AUDIO_EXTENSIONS,
) -> list[Path]:
    """folder 内の音声ファイルを名前順で返す。拡張子の大文字小文字は区別しない。"""
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"フォルダが存在しません: {folder}")
    exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions}
    candidates = folder.rglob("*") if recursive else folder.iterdir()
    return sorted(
        p
        for p in candidates
        if p.is_file() and p.suffix.lower() in exts and not p.name.startswith(".")
    )


# --------------------------------------------------------------------------
# 機能 2: モデルの読み込み
# --------------------------------------------------------------------------
def load_model(name: str = DEFAULT_MODEL, device: str = "auto", compute_type: str = "default"):
    """faster-whisper のモデルを読み込む。初回は Hugging Face Hub から取得する。"""
    from faster_whisper import WhisperModel  # 重い依存なので必要時に読み込む

    logger.info("モデルを読み込みます: %s (device=%s, compute_type=%s)", name, device, compute_type)
    return WhisperModel(name, device=device, compute_type=compute_type)


# --------------------------------------------------------------------------
# 機能 3: 1 ファイルの文字起こし
# --------------------------------------------------------------------------
def transcribe_file(
    model: Any,
    path: Path,
    language: str | None = None,
    beam_size: int = 5,
    vad_filter: bool = True,
    initial_prompt: str | None = None,
    model_name: str = DEFAULT_MODEL,
) -> Transcript:
    """model で path を文字起こしする。language=None のとき言語を自動判定する。"""
    segments_iter, info = model.transcribe(
        str(path),
        language=language,
        beam_size=beam_size,
        vad_filter=vad_filter,  # 無音区間を除去し、無音部での誤出力を抑える
        initial_prompt=initial_prompt,
    )
    segments = [
        Segment(start=float(s.start), end=float(s.end), text=s.text.strip())
        for s in segments_iter  # ジェネレータ。ここで実際の認識処理が走る
        if s.text.strip()
    ]
    return Transcript(
        source=Path(path).name,
        language=info.language,
        language_probability=float(info.language_probability),
        duration=float(info.duration),
        model=model_name,
        segments=segments,
    )


# --------------------------------------------------------------------------
# 機能 4: 出力形式への変換
# --------------------------------------------------------------------------
def format_timestamp(seconds: float) -> str:
    """秒を SRT の時刻表記 HH:MM:SS,mmm に変換する。"""
    if seconds < 0:
        raise ValueError(f"時刻は 0 以上である必要があります: {seconds}")
    total_ms = int(round(seconds * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def to_txt(transcript: Transcript) -> str:
    return transcript.text + ("\n" if transcript.segments else "")


def to_srt(transcript: Transcript) -> str:
    blocks = [
        f"{i}\n{format_timestamp(s.start)} --> {format_timestamp(s.end)}\n{s.text}\n"
        for i, s in enumerate(transcript.segments, start=1)
    ]
    return "\n".join(blocks)


def to_json(transcript: Transcript) -> str:
    data = asdict(transcript)
    data["text"] = transcript.text
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


FORMATTERS: dict[str, Callable[[Transcript], str]] = {
    "txt": to_txt,
    "srt": to_srt,
    "json": to_json,
}


# --------------------------------------------------------------------------
# 機能 5: 出力ファイルの書き込み
# --------------------------------------------------------------------------
def output_paths(
    audio: Path, input_dir: Path, output_dir: Path, formats: Sequence[str]
) -> dict[str, Path]:
    """出力先を返す。同名で拡張子違いの音声が衝突しないよう、元の拡張子を残す。

    例: sub/a.mp3 -> <output_dir>/sub/a.mp3.txt
    """
    relative = Path(audio).relative_to(input_dir)
    return {f: Path(output_dir) / relative.parent / f"{relative.name}.{f}" for f in formats}


def write_outputs(transcript: Transcript, paths: dict[str, Path]) -> list[Path]:
    """各形式を UTF-8 で書き込む。一時ファイル経由で置換し、中断時に不完全な出力を残さない。"""
    written = []
    for fmt, path in paths.items():
        content = FORMATTERS[fmt](transcript)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        written.append(path)
    return written


# --------------------------------------------------------------------------
# 機能 6: 処理済み判定
# --------------------------------------------------------------------------
def should_skip(paths: dict[str, Path], overwrite: bool) -> bool:
    """指定した全形式の出力が既にあり、上書き指定がなければ True。"""
    return not overwrite and bool(paths) and all(p.exists() for p in paths.values())


# --------------------------------------------------------------------------
# 機能 7: フォルダ一括処理
# --------------------------------------------------------------------------
def process_folder(
    input_dir: Path,
    output_dir: Path,
    *,
    model_loader: Callable[[], Any],
    formats: Sequence[str] = OUTPUT_FORMATS,
    recursive: bool = False,
    overwrite: bool = False,
    language: str | None = None,
    beam_size: int = 5,
    vad_filter: bool = True,
    initial_prompt: str | None = None,
    model_name: str = DEFAULT_MODEL,
) -> Summary:
    """input_dir 内の全音声ファイルを処理する。

    1 ファイルの失敗では止めず、残りを続行する。モデルは最初に必要になった時点で
    1 度だけ読み込む (全件スキップなら読み込まない)。モデル読み込みの失敗は例外として送出する。
    """
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    summary = Summary()
    files = find_audio_files(input_dir, recursive=recursive)
    logger.info("対象ファイル: %d 件", len(files))
    model = None

    for index, audio in enumerate(files, start=1):
        name = str(audio.relative_to(input_dir))
        paths = output_paths(audio, input_dir, output_dir, formats)
        if should_skip(paths, overwrite):
            logger.info("[%d/%d] スキップ (出力済み): %s", index, len(files), name)
            summary.skipped.append(name)
            continue

        if model is None:
            model = model_loader()

        logger.info("[%d/%d] 文字起こし中: %s", index, len(files), name)
        started = time.monotonic()
        try:
            transcript = transcribe_file(
                model,
                audio,
                language=language,
                beam_size=beam_size,
                vad_filter=vad_filter,
                initial_prompt=initial_prompt,
                model_name=model_name,
            )
            write_outputs(transcript, paths)
        except Exception as exc:  # 1 件の失敗で全体を止めない
            logger.error("[%d/%d] 失敗: %s (%s: %s)", index, len(files), name, type(exc).__name__, exc)
            summary.failed[name] = f"{type(exc).__name__}: {exc}"
            continue

        logger.info(
            "[%d/%d] 完了: %s (音声 %.1f 秒, 言語 %s, 処理 %.1f 秒)",
            index, len(files), name, transcript.duration, transcript.language,
            time.monotonic() - started,
        )
        summary.succeeded.append(name)

    return summary


# --------------------------------------------------------------------------
# 機能 8: コマンドライン
# --------------------------------------------------------------------------
def parse_formats(value: str) -> list[str]:
    formats = [v.strip().lower() for v in value.split(",") if v.strip()]
    unknown = [f for f in formats if f not in OUTPUT_FORMATS]
    if not formats or unknown:
        raise argparse.ArgumentTypeError(
            f"出力形式は {','.join(OUTPUT_FORMATS)} から指定してください: {value!r}"
        )
    return list(dict.fromkeys(formats))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="フォルダ内の音声ファイルをすべて文字起こしする。")
    p.add_argument("input_dir", type=Path, help="音声ファイルのあるフォルダ")
    p.add_argument("-o", "--output-dir", type=Path, default=None,
                   help="出力先 (既定: <input_dir>/transcripts)")
    p.add_argument("-m", "--model", default=DEFAULT_MODEL,
                   help=f"Whisper モデル名またはローカルパス (既定: {DEFAULT_MODEL})")
    p.add_argument("-l", "--language", default=None,
                   help="言語コード。例: ja, en (既定: 自動判定)")
    p.add_argument("-f", "--formats", type=parse_formats, default=list(OUTPUT_FORMATS),
                   help="出力形式をカンマ区切りで指定 (既定: txt,srt,json)")
    p.add_argument("-r", "--recursive", action="store_true", help="サブフォルダも処理する")
    p.add_argument("--overwrite", action="store_true", help="出力済みのファイルも再処理する")
    p.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    p.add_argument("--compute-type", default="default",
                   help="CTranslate2 の計算精度。例: float16, int8 (既定: default)")
    p.add_argument("--beam-size", type=int, default=5)
    p.add_argument("--no-vad", action="store_true", help="無音区間の除去 (VAD) を無効にする")
    p.add_argument("--initial-prompt", default=None,
                   help="固有名詞や専門用語を認識させるための手がかり文")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: Sequence[str] | None = None, model_loader: Callable[[], Any] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )

    if not args.input_dir.is_dir():
        logger.error("入力フォルダが存在しません: %s", args.input_dir)
        return EXIT_USAGE
    output_dir = args.output_dir or args.input_dir / "transcripts"
    loader = model_loader or (lambda: load_model(args.model, args.device, args.compute_type))

    try:
        summary = process_folder(
            args.input_dir,
            output_dir,
            model_loader=loader,
            formats=args.formats,
            recursive=args.recursive,
            overwrite=args.overwrite,
            language=args.language,
            beam_size=args.beam_size,
            vad_filter=not args.no_vad,
            initial_prompt=args.initial_prompt,
            model_name=args.model,
        )
    except Exception as exc:  # process_folder から出るのはモデル読み込みの失敗
        logger.error("モデルを読み込めませんでした: %s: %s", type(exc).__name__, exc)
        return EXIT_MODEL_ERROR

    if summary.total == 0:
        logger.warning("音声ファイルが見つかりませんでした: %s", args.input_dir)
    logger.info(
        "結果: 成功 %d 件 / スキップ %d 件 / 失敗 %d 件 (出力先: %s)",
        len(summary.succeeded), len(summary.skipped), len(summary.failed), output_dir,
    )
    for name, reason in summary.failed.items():
        logger.info("  失敗: %s -> %s", name, reason)
    return EXIT_PARTIAL_FAILURE if summary.failed else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
