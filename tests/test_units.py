"""機能 1〜6 の単体テスト。テスト ID は docs/TEST_SPEC.md と対応する。"""

import json
import sys
from types import SimpleNamespace

import pytest

import transcribe_folder as tf
from conftest import FakeModel


# ---- 機能 1: find_audio_files -------------------------------------------
def test_T1_1_finds_audio_sorted_case_insensitive(audio_dir):
    assert [p.name for p in tf.find_audio_files(audio_dir)] == ["a.wav", "b.MP3"]


def test_T1_2_recursive_includes_subfolders(audio_dir):
    found = [str(p.relative_to(audio_dir)) for p in tf.find_audio_files(audio_dir, recursive=True)]
    assert found == ["a.wav", "b.MP3", "sub/c.m4a"]


def test_T1_3_missing_folder_raises(tmp_path):
    with pytest.raises(NotADirectoryError):
        tf.find_audio_files(tmp_path / "none")


def test_T1_4_empty_folder_returns_empty(tmp_path):
    assert tf.find_audio_files(tmp_path) == []


# ---- 機能 2: load_model --------------------------------------------------
def test_T2_1_load_model_passes_arguments(monkeypatch):
    created = {}

    class Stub:
        def __init__(self, name, device, compute_type):
            created.update(name=name, device=device, compute_type=compute_type)

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Stub))
    model = tf.load_model("large-v3", device="cpu", compute_type="int8")
    assert isinstance(model, Stub)
    assert created == {"name": "large-v3", "device": "cpu", "compute_type": "int8"}


def test_T2_2_default_model_is_large_v3():
    assert tf.DEFAULT_MODEL == "large-v3"
    assert tf.build_parser().parse_args(["x"]).model == "large-v3"


# ---- 機能 3: transcribe_file ---------------------------------------------
def test_T3_1_returns_transcript_with_stripped_segments(fake_model, tmp_path):
    t = tf.transcribe_file(fake_model, tmp_path / "a.wav")
    assert [(s.start, s.end, s.text) for s in t.segments] == [(0.0, 1.5, "こんにちは"), (1.5, 3.0, "テストです")]
    assert (t.source, t.language, t.duration) == ("a.wav", "ja", 3.0)
    assert t.text == "こんにちは\nテストです"


def test_T3_2_options_reach_the_model(fake_model, tmp_path):
    tf.transcribe_file(fake_model, tmp_path / "a.wav", language="en", beam_size=3,
                       vad_filter=False, initial_prompt="用語")
    _, kwargs = fake_model.calls[0]
    assert kwargs == {"language": "en", "beam_size": 3, "vad_filter": False, "initial_prompt": "用語"}


def test_T3_3_empty_segments_are_dropped(tmp_path):
    model = FakeModel(segments=[(0, 1, "   "), (1, 2, "あ")])
    assert [s.text for s in tf.transcribe_file(model, tmp_path / "a.wav").segments] == ["あ"]


# ---- 機能 4: 出力形式への変換 ---------------------------------------------
@pytest.mark.parametrize(
    "seconds, expected",
    [(0, "00:00:00,000"), (1.5, "00:00:01,500"), (59.9996, "00:01:00,000"), (3661.234, "01:01:01,234")],
)
def test_T4_1_format_timestamp(seconds, expected):
    assert tf.format_timestamp(seconds) == expected


def test_T4_2_format_timestamp_rejects_negative():
    with pytest.raises(ValueError):
        tf.format_timestamp(-0.1)


def test_T4_3_to_txt(transcript):
    assert tf.to_txt(transcript) == "こんにちは\nテストです\n"


def test_T4_4_to_srt(transcript):
    assert tf.to_srt(transcript) == (
        "1\n00:00:00,000 --> 00:00:01,500\nこんにちは\n\n"
        "2\n00:00:01,500 --> 01:01:01,234\nテストです\n"
    )


def test_T4_5_to_json_is_valid_and_keeps_japanese(transcript):
    raw = tf.to_json(transcript)
    data = json.loads(raw)
    assert "こんにちは" in raw  # \uXXXX にエスケープされていない
    assert data["language"] == "ja" and data["model"] == "large-v3"
    assert data["text"] == "こんにちは\nテストです"
    assert data["segments"][1] == {"start": 1.5, "end": 3661.234, "text": "テストです"}


def test_T4_6_empty_transcript_gives_empty_outputs():
    empty = tf.Transcript("a.wav", "ja", 0.5, 1.0, "large-v3", [])
    assert tf.to_txt(empty) == "" and tf.to_srt(empty) == ""
    assert json.loads(tf.to_json(empty))["segments"] == []


# ---- 機能 5: 出力ファイルの書き込み ----------------------------------------
def test_T5_1_output_paths_keep_extension_and_subfolder(tmp_path):
    paths = tf.output_paths(tmp_path / "in/sub/a.mp3", tmp_path / "in", tmp_path / "out", ["txt", "srt"])
    assert paths == {"txt": tmp_path / "out/sub/a.mp3.txt", "srt": tmp_path / "out/sub/a.mp3.srt"}


def test_T5_2_write_outputs_creates_utf8_files(transcript, tmp_path):
    paths = tf.output_paths(tmp_path / "in/sub/a.wav", tmp_path / "in", tmp_path / "out", tf.OUTPUT_FORMATS)
    written = tf.write_outputs(transcript, paths)
    assert sorted(written) == sorted(paths.values())
    assert paths["txt"].read_text(encoding="utf-8") == "こんにちは\nテストです\n"
    assert paths["srt"].read_text(encoding="utf-8").startswith("1\n00:00:00,000")
    assert json.loads(paths["json"].read_text(encoding="utf-8"))["source"] == "a.wav"


def test_T5_3_no_partial_file_when_write_fails(transcript, tmp_path, monkeypatch):
    def boom(_):
        raise RuntimeError("format error")

    monkeypatch.setitem(tf.FORMATTERS, "srt", boom)
    paths = tf.output_paths(tmp_path / "a.wav", tmp_path, tmp_path / "out", ["srt"])
    with pytest.raises(RuntimeError):
        tf.write_outputs(transcript, paths)
    assert not paths["srt"].exists()
    assert not list(tmp_path.rglob("*.tmp"))  # 一時ファイルも残さない


# ---- 機能 6: should_skip -------------------------------------------------
def test_T6_1_skip_only_when_all_outputs_exist(tmp_path):
    paths = {"txt": tmp_path / "a.txt", "srt": tmp_path / "a.srt"}
    assert tf.should_skip(paths, overwrite=False) is False
    paths["txt"].touch()
    assert tf.should_skip(paths, overwrite=False) is False  # 一部だけでは再処理する
    paths["srt"].touch()
    assert tf.should_skip(paths, overwrite=False) is True


def test_T6_2_overwrite_disables_skip(tmp_path):
    paths = {"txt": tmp_path / "a.txt"}
    paths["txt"].touch()
    assert tf.should_skip(paths, overwrite=True) is False
