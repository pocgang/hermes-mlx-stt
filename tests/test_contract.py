import io
import secrets
import wave
from threading import Event, Thread

import httpx
import numpy as np
import pytest
from openai import OpenAI

from hermes_mlx_stt.audio import RATE, AudioTooLong, decode
from hermes_mlx_stt.server import MAX_BODY, MODEL_ALIAS, load_transcriber, make_app


def clip(seconds=0.25):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        w.writeframes(bytes(int(seconds * RATE) * 2))
    return buf.getvalue()


@pytest.fixture
def service():
    calls = []

    def fake(samples, language):
        calls.append((len(samples), language))
        return "fixture transcript"

    token = secrets.token_hex(32)
    return make_app(token, fake), token, calls


def send(app, token, *, payload=None, **fields):
    data = {
        "model": MODEL_ALIAS,
        "file": (io.BytesIO(clip() if payload is None else payload), "voice.wav"),
        **fields,
    }
    return app.test_client().post(
        "/v1/audio/transcriptions", data=data, headers={"Authorization": f"Bearer {token}"}
    )


def test_native_sdk_shape(service):
    app, token, calls = service
    with httpx.Client(transport=httpx.WSGITransport(app=app)) as transport:
        with OpenAI(
            api_key=token,
            base_url="http://test.invalid/v1",
            http_client=transport,
            max_retries=0,
        ) as client:
            response = client.audio.transcriptions.create(
                model=MODEL_ALIAS,
                file=("voice.wav", clip()),
                response_format="json",
                language="de",
            )
    assert response.text == "fixture transcript"
    assert calls == [(4000, "de")]


def test_auto_language(service):
    app, token, calls = service
    assert send(app, token).status_code == 200
    assert calls == [(4000, None)]


@pytest.mark.parametrize("token", ["", "incorrect"])
def test_auth_precedes_decode(service, token):
    app, _, calls = service
    assert send(app, token, payload=b"not audio").status_code == 401
    assert not calls


def test_rejects_unset_service_token():
    with pytest.raises(ValueError):
        make_app("${LOCAL_STT_TOKEN}", lambda *_: "")


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"model": "other-model"}, 400),
        ({"response_format": "srt"}, 400),
        ({"file": ""}, 415),
        ({"prompt": "not supported"}, 400),
        ({"language": "not a code"}, 400),
        ({"model": [MODEL_ALIAS, MODEL_ALIAS]}, 400),
    ],
)
def test_contract_errors(service, fields, status):
    app, token, calls = service
    assert send(app, token, **fields).status_code == status
    assert not calls


def test_bad_file_and_body_limit(service):
    app, token, calls = service
    assert send(app, token, payload=b"invalid").status_code == 400
    assert send(app, token, payload=bytes(MAX_BODY)).status_code == 413
    assert not calls


def test_duration_uses_decoded_samples():
    assert len(decode(io.BytesIO(clip(1)), max_seconds=1)) == RATE
    with pytest.raises(AudioTooLong):
        decode(io.BytesIO(clip(1.01)), max_seconds=1)


def test_busy_does_not_queue_and_recovers():
    entered, finish = Event(), Event()

    def hold(*_):
        entered.set()
        assert finish.wait(5)
        return "done"

    token = secrets.token_hex(32)
    app = make_app(token, hold)
    result = []
    worker = Thread(target=lambda: result.append(send(app, token).status_code))
    worker.start()
    try:
        assert entered.wait(5)
        assert send(app, token).status_code == 429
    finally:
        finish.set()
        worker.join(timeout=5)
    assert result == [200]
    assert send(app, token).status_code == 200


def test_backend_error_redacted():
    def broken(*_):
        raise RuntimeError("sensitive-example")

    token = secrets.token_hex(32)
    result = send(make_app(token, broken), token)
    assert result.status_code == 500
    assert b"sensitive-example" not in result.data


def test_local_checkpoint_only(tmp_path):
    with pytest.raises(ValueError):
        load_transcriber(tmp_path / "not-installed")


def test_health_and_no_model_management(service):
    app, *_ = service
    assert app.test_client().get("/health").json == {"status": "ready"}
    assert app.test_client().post("/v1/models").status_code == 404


@pytest.mark.parametrize(("fmt", "codec"), [("ogg", "libopus"), ("mp4", "aac")])
def test_voice_containers_with_real_decoder(service, fmt, codec):
    import av

    buffer = io.BytesIO()
    with av.open(buffer, mode="w", format=fmt) as container:
        stream = container.add_stream(codec, rate=48000)
        stream.layout = "mono"
        frame = av.AudioFrame.from_ndarray(
            np.zeros((1, 12000), dtype=np.int16), format="s16", layout="mono"
        )
        frame.sample_rate = 48000
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            container.mux(packet)
    app, token, calls = service
    assert send(app, token, payload=buffer.getvalue()).status_code == 200
    assert RATE // 5 <= calls[0][0] <= RATE // 3


def test_missing_file_in_multipart(service):
    app, token, calls = service
    result = app.test_client().post(
        "/v1/audio/transcriptions",
        data={"model": MODEL_ALIAS},
        content_type="multipart/form-data",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert result.status_code == 400
    assert not calls


def test_overlong_audio_never_reaches_model(service):
    app, token, calls = service
    assert send(app, token, payload=clip(121)).status_code == 413
    assert not calls
