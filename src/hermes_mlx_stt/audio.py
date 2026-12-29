"""Read the first audio stream in memory; never hand the decoder an upload path."""

from io import BytesIO

import av
import numpy as np

RATE = 16_000
MAX_SECONDS = 120


class InvalidAudio(ValueError):
    pass


class AudioTooLong(Exception):
    pass


def _deny_external_io(*_args):
    raise OSError("external media is disabled")


def decode(source: BytesIO, max_seconds: int = MAX_SECONDS) -> np.ndarray:
    parts = []
    count = 0
    resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)

    def append(frame: av.AudioFrame | None) -> None:
        nonlocal count
        for output in resampler.resample(frame):
            count += output.samples
            if count > RATE * max_seconds:
                raise AudioTooLong
            parts.append(output.to_ndarray().ravel())

    try:
        with av.open(
            source,
            io_open=_deny_external_io,
            options={"format_whitelist": "wav,ogg,mov", "protocol_whitelist": "pipe"},
        ) as container:
            if not container.streams.audio:
                raise InvalidAudio
            for frame in container.decode(audio=0):
                append(frame)
            append(None)
    except (av.error.FFmpegError, OSError, ValueError) as error:
        raise InvalidAudio from error
    if not count:
        raise InvalidAudio
    return np.concatenate(parts)
