![Hermes MLX STT: Hermes on the Pi, speech recognition on the Mac](assets/banner.svg)

# Hermes MLX STT

Keep Hermes on your Raspberry Pi. Send its voice notes over your tailnet to an Apple Silicon Mac running Qwen3-ASR. The Mac returns text to Hermes through its existing transcription client. You don't need an OpenAI account or a second Pi service.

**[Install on Mac and Pi](docs/install.md)** · **[Model choice and evaluation](docs/research.md)**

[Hermes on a Pi transcribed a synthetic German clip](docs/research.md#what-ran-on-the-pi) using the Mac. The gateway restarted with the tested settings. A real Slack voice note through that gateway is still unverified.

| On the Pi | On the Mac |
| --- | --- |
| Hermes sends a voice note to your private HTTPS address. | Tailscale Serve forwards it to a loopback listener. |
| Hermes requests `qwen-local` with a dedicated token. | MLX runs one preloaded checkpoint. Clients cannot select another. |
| Hermes receives the transcript, or an error if the Mac is unavailable. | The service keeps uploads in memory, returns JSON, and doesn't log transcripts. |

The endpoint accepts WAV, Ogg/Opus and M4A. It rejects requests over 12 MiB including form fields, audio over two minutes and overlapping transcriptions. Hermes can retry some errors after converting a clip to M4A.

### Ask an agent to install it

> Follow [the install guide](docs/install.md). Keep Hermes on the Pi and the model on the Mac. Inspect my active Hermes profile and the existing Tailscale Serve routes first. Don't replace a route, use a paid key, or send voice notes to a fallback provider. Back up my STT settings. Test a clip I approve from the Pi before restarting my gateway. Tell me what passed and how to undo the change. Never print the token or my transcript.

### Test it without a model

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install '.[test]'
.venv/bin/python -m pytest -q
```

These tests exercise the OpenAI SDK request, real audio decoding, limits and failure responses. A test double produces the transcript. For speech quality or speed, use the [device test](docs/research.md#measure-on-your-devices).

[MIT](LICENSE) covers this code and artwork. Model weights use their own license.
