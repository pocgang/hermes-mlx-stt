"""An OpenAI-compatible transcription endpoint for one local model."""

import argparse
import hmac
import os
import re
import sys
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from threading import Lock

import numpy as np
from flask import Flask, Request, jsonify, request
from waitress import serve
from werkzeug.exceptions import HTTPException

from .audio import AudioTooLong, InvalidAudio, decode

MODEL_ALIAS = "qwen-local"
MAX_BODY = 12 * 1024 * 1024
Transcribe = Callable[[np.ndarray, str | None], str]


class MemoryRequest(Request):
    # Werkzeug otherwise spills larger file parts to temporary files.
    def _get_file_stream(self, *args, **kwargs) -> BytesIO:
        return BytesIO()


def validate_token(token: str) -> None:
    if not re.fullmatch(r"[a-fA-F0-9]{64}", token):
        raise ValueError("LOCAL_STT_TOKEN must be a dedicated 32-byte hex token")


def make_app(token: str, transcribe: Transcribe) -> Flask:
    validate_token(token)
    app = Flask(__name__, static_folder=None)
    app.request_class = MemoryRequest
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_BODY, MAX_FORM_MEMORY_SIZE=128 * 1024, MAX_FORM_PARTS=5
    )
    busy = Lock()
    expected = f"Bearer {token}".encode()

    def failure(reason: str, status: int):
        return jsonify(error={"message": reason}), status

    @app.errorhandler(HTTPException)
    def http_error(error):
        return failure(error.name, error.code)

    @app.get("/health")
    def health():
        return jsonify(status="ready")

    @app.post("/v1/audio/transcriptions")
    def transcription():
        supplied = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(supplied, expected):
            return failure("Unauthorized", 401)
        if request.mimetype != "multipart/form-data":
            return failure("Expected multipart/form-data", 415)
        if not busy.acquire(blocking=False):
            return failure("Transcriber busy", 429)
        try:
            if request.form.get("model") != MODEL_ALIAS:
                return failure("Unknown model", 400)
            if set(request.form) - {"model", "language", "response_format"}:
                return failure("Unexpected field", 400)
            if request.form.get("response_format", "json") != "json":
                return failure("Only JSON responses are available", 400)
            if any(len(values) != 1 for _, values in request.form.lists()):
                return failure("Duplicate form field", 400)
            if set(request.files) != {"file"} or len(request.files.getlist("file")) != 1:
                return failure("One audio file is required", 400)
            language = request.form.get("language") or None
            if language and not re.fullmatch(r"[a-zA-Z]{2,3}([_-][a-zA-Z]{2,8})?", language):
                return failure("Expected an ISO language code", 400)
            samples = decode(request.files["file"].stream)
            text = transcribe(samples, language)
            return jsonify(text=text)
        except AudioTooLong:
            return failure("Audio exceeds 120 seconds", 413)
        except InvalidAudio:
            return failure("Invalid file or unsupported audio format", 400)
        except HTTPException:
            raise
        except Exception:
            # SDK and decoder exceptions can contain user input.
            return failure("Transcription failed", 500)
        finally:
            busy.release()

    return app


def load_transcriber(model_dir: Path) -> Transcribe:
    if not (model_dir / "config.json").is_file() or not any(model_dir.glob("*.safetensors")):
        raise ValueError("Expected a complete local Qwen3-ASR snapshot")
    os.environ["HF_HUB_OFFLINE"] = "1"
    from mlx_audio.stt import load

    model = load(str(model_dir.resolve()))

    def transcribe(audio: np.ndarray, language: str | None) -> str:
        return model.generate(audio, language=language, verbose=False).text

    return transcribe


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    token = os.environ.get("LOCAL_STT_TOKEN", "")
    try:
        validate_token(token)
        transcribe = load_transcriber(args.model_dir)
    except (ValueError, ImportError) as error:
        sys.exit(str(error))
    serve(
        make_app(token, transcribe),
        host="127.0.0.1",
        port=args.port,
        threads=2,
        connection_limit=12,
        max_request_body_size=MAX_BODY,
        inbuf_overflow=MAX_BODY + 65_536,
        channel_timeout=90,
    )
