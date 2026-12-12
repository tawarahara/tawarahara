"""実モデルを使う結合テスト。合成した英語音声を文字起こしし、内容を照合する。

実行: pytest -m integration
モデルは環境変数 TRANSCRIBE_TEST_MODEL で指定する (既定: tiny。本番相当は large-v3)。
FFmpeg (flite フィルタ付き) とモデルを取得できる環境が必要。なければスキップする。
"""

import os
import re
import shutil
import subprocess

import pytest

import transcribe_folder as tf

pytestmark = pytest.mark.integration

SPOKEN = "The quick brown fox jumps over the lazy dog. Today is a good day to record a meeting."
EXPECTED_WORDS = ["quick", "brown", "fox", "lazy", "dog", "today", "good", "day", "record", "meeting"]
MODEL = os.environ.get("TRANSCRIBE_TEST_MODEL", "tiny")


def synthesize(path, text):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg がありません")
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"flite=text='{text}':voice=slt", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip(f"音声を合成できません: {result.stderr.strip()[:200]}")


@pytest.fixture(scope="module")
def speech_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("speech")
    synthesize(d / "voice1.wav", SPOKEN)
    synthesize(d / "voice2.mp3", SPOKEN)  # 圧縮形式もデコードできることを確認する
    (d / "broken.wav").write_bytes(b"not an audio file")
    return d


@pytest.fixture(scope="module")
def result(speech_dir):
    try:
        model = tf.load_model(MODEL, device="cpu")
    except Exception as exc:
        pytest.skip(f"モデル {MODEL} を読み込めません: {exc}")
    out = speech_dir / "out"
    summary = tf.process_folder(speech_dir, out, model_loader=lambda: model, model_name=MODEL)
    return summary, out


def test_T9_1_real_audio_is_transcribed(result):
    summary, out = result
    assert summary.succeeded == ["voice1.wav", "voice2.mp3"]
    for name in summary.succeeded:
        words = set(re.findall(r"[a-z]+", (out / f"{name}.txt").read_text(encoding="utf-8").lower()))
        hit = [w for w in EXPECTED_WORDS if w in words]
        assert len(hit) >= 8, f"{name}: 一致 {len(hit)}/10 {hit}"


def test_T9_2_language_and_timestamps(result):
    import json

    _, out = result
    data = json.loads((out / "voice1.wav.json").read_text(encoding="utf-8"))
    assert data["language"] == "en"
    assert 3.0 < data["duration"] < 15.0
    assert all(0 <= s["start"] < s["end"] <= data["duration"] + 0.5 for s in data["segments"])
    assert re.search(r"\d\d:\d\d:\d\d,\d{3} --> \d\d:\d\d:\d\d,\d{3}", (out / "voice1.wav.srt").read_text())


def test_T9_3_broken_file_fails_alone(result):
    summary, out = result
    assert list(summary.failed) == ["broken.wav"]
    assert not (out / "broken.wav.txt").exists()
