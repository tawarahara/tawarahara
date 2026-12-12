"""機能 7 (フォルダ一括処理) と機能 8 (コマンドライン) のテスト。"""

import json

import pytest

import transcribe_folder as tf
from conftest import FakeModel


def run(audio_dir, model, **kwargs):
    loads = []

    def loader():
        loads.append(1)
        return model

    summary = tf.process_folder(audio_dir, audio_dir / "out", model_loader=loader, **kwargs)
    return summary, loads


# ---- 機能 7: process_folder ----------------------------------------------
def test_T7_1_processes_every_audio_file(audio_dir, fake_model):
    summary, loads = run(audio_dir, fake_model, recursive=True)
    assert summary.succeeded == ["a.wav", "b.MP3", "sub/c.m4a"]
    assert not summary.failed and not summary.skipped
    assert len(loads) == 1  # モデルの読み込みは 1 回だけ
    for name in summary.succeeded:
        for fmt in tf.OUTPUT_FORMATS:
            assert (audio_dir / "out" / f"{name}.{fmt}").is_file()


def test_T7_2_one_failure_does_not_stop_the_rest(audio_dir):
    summary, _ = run(audio_dir, FakeModel(fail_on={"a.wav"}))
    assert summary.succeeded == ["b.MP3"]
    assert summary.failed == {"a.wav": "RuntimeError: decode error"}
    assert not (audio_dir / "out" / "a.wav.txt").exists()


def test_T7_3_second_run_skips_and_does_not_load_model(audio_dir, fake_model):
    run(audio_dir, fake_model)
    summary, loads = run(audio_dir, fake_model)
    assert summary.skipped == ["a.wav", "b.MP3"] and not summary.succeeded
    assert loads == []
    assert len(fake_model.calls) == 2  # 2 回目は認識処理を呼ばない


def test_T7_4_overwrite_reprocesses(audio_dir, fake_model):
    run(audio_dir, fake_model)
    summary, _ = run(audio_dir, fake_model, overwrite=True)
    assert summary.succeeded == ["a.wav", "b.MP3"]
    assert len(fake_model.calls) == 4


def test_T7_5_formats_limit_the_outputs(audio_dir, fake_model):
    run(audio_dir, fake_model, formats=["txt"])
    assert sorted(p.name for p in (audio_dir / "out").iterdir()) == ["a.wav.txt", "b.MP3.txt"]


def test_T7_6_model_load_error_propagates(audio_dir):
    def loader():
        raise OSError("model not found")

    with pytest.raises(OSError):
        tf.process_folder(audio_dir, audio_dir / "out", model_loader=loader)


# ---- 機能 8: コマンドライン ------------------------------------------------
def test_T8_1_exit_0_and_default_output_dir(audio_dir, fake_model):
    assert tf.main([str(audio_dir)], model_loader=lambda: fake_model) == tf.EXIT_OK
    data = json.loads((audio_dir / "transcripts" / "a.wav.json").read_text(encoding="utf-8"))
    assert data["text"] == "こんにちは\nテストです"


def test_T8_2_exit_1_when_some_files_fail(audio_dir):
    model = FakeModel(fail_on={"b.MP3"})
    assert tf.main([str(audio_dir)], model_loader=lambda: model) == tf.EXIT_PARTIAL_FAILURE


def test_T8_3_exit_2_when_folder_missing(tmp_path, fake_model):
    assert tf.main([str(tmp_path / "none")], model_loader=lambda: fake_model) == tf.EXIT_USAGE


def test_T8_4_exit_3_when_model_cannot_load(audio_dir):
    def loader():
        raise OSError("model not found")

    assert tf.main([str(audio_dir)], model_loader=loader) == tf.EXIT_MODEL_ERROR


def test_T8_5_exit_0_when_no_audio(tmp_path, fake_model):
    assert tf.main([str(tmp_path)], model_loader=lambda: fake_model) == tf.EXIT_OK


def test_T8_6_options_are_passed_through(audio_dir, fake_model, tmp_path):
    out = tmp_path / "o"
    code = tf.main(
        [str(audio_dir), "-o", str(out), "-l", "ja", "-f", "txt,srt", "-r", "--no-vad",
         "--beam-size", "2", "--initial-prompt", "議事録"],
        model_loader=lambda: fake_model,
    )
    assert code == tf.EXIT_OK
    assert sorted(p.name for p in out.rglob("*") if p.is_file()) == [
        "a.wav.srt", "a.wav.txt", "b.MP3.srt", "b.MP3.txt", "c.m4a.srt", "c.m4a.txt"]
    assert fake_model.calls[0][1] == {
        "language": "ja", "beam_size": 2, "vad_filter": False, "initial_prompt": "議事録"}


def test_T8_7_invalid_format_is_rejected(audio_dir):
    with pytest.raises(SystemExit) as exc:
        tf.main([str(audio_dir), "-f", "docx"])
    assert exc.value.code == 2
