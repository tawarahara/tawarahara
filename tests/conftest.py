"""テスト共通の部品。実モデルの代わりに FakeModel を使い、単体テストをモデルなしで実行する。"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import transcribe_folder as tf  # noqa: E402


class FakeModel:
    """faster_whisper.WhisperModel と同じ transcribe() の形を持つ代用品。"""

    def __init__(self, segments=None, language="ja", fail_on=()):
        self.segments = segments if segments is not None else [(0.0, 1.5, " こんにちは "), (1.5, 3.0, "テストです")]
        self.language = language
        self.fail_on = set(fail_on)  # このファイル名のとき例外を出す
        self.calls = []

    def transcribe(self, path, **kwargs):
        self.calls.append((Path(path).name, kwargs))
        if Path(path).name in self.fail_on:
            raise RuntimeError("decode error")
        segs = (SimpleNamespace(start=s, end=e, text=t) for s, e, t in self.segments)
        info = SimpleNamespace(language=self.language, language_probability=0.98, duration=3.0)
        return segs, info


@pytest.fixture
def fake_model():
    return FakeModel()


@pytest.fixture
def audio_dir(tmp_path):
    """音声 3 件 (うち 1 件はサブフォルダ) と対象外 2 件を持つフォルダ。中身は空でよい。"""
    d = tmp_path / "rec"
    (d / "sub").mkdir(parents=True)
    for name in ["b.MP3", "a.wav", "sub/c.m4a", "memo.txt", ".hidden.wav"]:
        (d / name).touch()
    return d


@pytest.fixture
def transcript():
    return tf.Transcript(
        source="a.wav",
        language="ja",
        language_probability=0.98,
        duration=3.0,
        model="large-v3",
        segments=[tf.Segment(0.0, 1.5, "こんにちは"), tf.Segment(1.5, 3661.234, "テストです")],
    )
