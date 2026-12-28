import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import analyse_frames
from analyse_frames import FrameObservation, analyse_clip


class FakeClient:
    """Stands in for Gemini, so tests need no key and no internet."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.models = self

    def generate_content(self, **kwargs):
        self.last_model = kwargs["model"]
        reply = self.answers.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(parsed=reply)


def answer(*numbers):
    return [FrameObservation(frame_number=n, summary="Empty yard", objects=[], hazards=[])
            for n in numbers]


@pytest.fixture
def images(tmp_path, monkeypatch):
    monkeypatch.setattr(analyse_frames.time, "sleep", lambda s: None)
    paths = [tmp_path / "1.jpg", tmp_path / "2.jpg"]
    for p in paths:
        p.write_bytes(b"image")
    return paths


def test_one_observation_per_frame(images):
    found, _ = analyse_clip(FakeClient(answer(1, 2)), images)
    assert len(found) == 2


def test_incomplete_answer_goes_to_next_model(images):
    found, model = analyse_clip(FakeClient(answer(1), answer(1, 2)), images)
    assert len(found) == 2 and model == analyse_frames.MODELS[1]


def test_busy_model_falls_back_to_next(images):
    busy = errors.ServerError(503, {"error": {"message": "overloaded"}})
    _, model = analyse_clip(FakeClient(busy, answer(1, 2)), images)
    assert model == analyse_frames.MODELS[1]


def test_wrong_key_stops_at_once(images):
    with pytest.raises(errors.ClientError):
        analyse_clip(FakeClient(errors.ClientError(400, {"error": {"message": "bad key"}})), images)


def test_gives_up_instead_of_saving_bad_data(images):
    with pytest.raises(SystemExit):
        analyse_clip(FakeClient(*[answer(1)] * len(analyse_frames.MODELS)), images, rounds=1)
