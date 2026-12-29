# Why this model and this API

The [Hermes transcription client](https://github.com/NousResearch/hermes-agent/blob/d8778557d325ba4ad5c7da02ec9717c7e7b72e66/speech/transcription/cloud.py#L154-L218) already sends an OpenAI-compatible multipart request and reads a JSON `text` field. The Pi needs a configuration change, not an inference runtime. [Hermes resolves credentials](https://github.com/NousResearch/hermes-agent/blob/d8778557d325ba4ad5c7da02ec9717c7e7b72e66/speech/transcription/cloud.py#L465-L532) differently for some private IPs and DNS names. Give it a dedicated token and an explicit URL.

[MLX Audio's Qwen3-ASR implementation](https://github.com/Neywa-Labs/mlx-audio/blob/5dbdf617b5d130fc4187f0267d46ad18fd6096b7/mlx_audio/stt/models/qwen3_asr/qwen3_asr.py) accepts a 16 kHz waveform and an optional language hint. The Mac decodes the upload in memory and loads a checkpoint at startup. The client cannot request a model download or modify the model. [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) supplies private HTTPS.

| Checkpoint | Weights | When to try it |
| --- | ---: | --- |
| [Qwen3-ASR 0.6B, 8-bit](https://huggingface.co/mlx-community/Qwen3-ASR-0.6B-8bit/tree/89e96d92ba34aca20b3e29fb10cc284097d1219f) | 1.01 GB | Start here for short voice notes. |
| [Qwen3-ASR 1.7B, 8-bit](https://huggingface.co/mlx-community/Qwen3-ASR-1.7B-8bit/tree/a8379a2e2f9e313c9292cdf1af4055ab56d50d55) | 2.46 GB | Compare when the smaller model misses words that matter. |

These are weight file sizes, not memory requirements. The model cards identify their license as Apache-2.0. No weights ship in this repository. We have no measured winner for your Mac.

## What ran on the Mac

On an M3 Max with 36 GB of memory, we ran the pinned 0.6B checkpoint with Python 3.11.13, MLX 0.33.0 and MLX Audio 0.6.13. The health endpoint reported ready 5.136 seconds after process start. With the model already on disk and Hugging Face in offline mode, the OpenAI SDK sent two synthetic speech clips over loopback, twice each:

| Clip | Audio duration | First request | Repeat |
| --- | ---: | ---: | ---: |
| German | 3.897 s | 1.519 s | 0.133 s |
| English | 3.191 s | 0.141 s | 0.135 s |

We sent the German clip first. All four transcripts matched their source sentences, including the negations. A request with the wrong token returned HTTP 401. This run didn't test human voices, the 1.7B checkpoint, Tailscale or the Hermes gateway on the Pi.

## What ran on the Pi

On 29 December 2026 we tested [this server revision](https://github.com/pocgang/hermes-mlx-stt/commit/477db2bb0eb77aef8b24cc6741e97c7b8f41de3b) with Hermes v1.1.2 (`d8778557d325`). The Mac ran the 0.6B checkpoint as a user LaunchAgent and listened only on loopback. A new Tailscale Serve route used private HTTPS. Existing routes stayed in place. Funnel was off for the new port.

| Pi test with the same synthetic German clip | Result |
| --- | --- |
| Multipart HTTPS request to the Mac | HTTP 200 in 0.773 s. Exact transcript. |
| Hermes `transcribe_audio` in the gateway's Python environment, with the two STT variables exported | Hermes reported provider `openai`. Exact transcript in 3.148 s. |

The initial Hermes preflight found literal `${...}` placeholders despite the values in the profile's `.env`. We stopped before sending audio. A dedicated systemd environment file supplied both values to the user service. After restart the gateway was active and its process environment matched both tested values.

These are two single requests, not a latency benchmark. The Hermes test invoked its transcription function directly. We haven't verified a Slack voice note through the running gateway, natural-speech accuracy or recovery after a device reboot.

## Measure on your devices

Use the same 20 or more consented clips for both models. Include your normal languages, background noise and short commands with names, numbers and negations. Keep recordings, reference texts and transcripts private.

1. Record each model's time from process start to `/health` ready. Count this as cold start.
2. With the model warm, time requests from the Pi until the last response byte. Compare median and p95 latency and the ratio of transcription time to clip duration.
3. Compare transcripts to human reference text. Count word errors and report any changed names, numbers or negations separately. Note the Mac model, memory, software versions and clip mix.
4. Send one approved clip through the running Hermes gateway and verify its answer. Check an unavailable Mac returns an error instead of sending audio elsewhere.

The SDK contract tests run with mocked inference. They don't measure speed, recognition quality, private network access or Hermes gateway behavior.
