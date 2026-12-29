# Install on Mac and Pi

Use an Apple Silicon Mac with Python 3.11, and a Pi with a working Hermes gateway. Both devices must already be on the same Tailscale network and allowed to connect. Start in a clone of this repository on the Mac. Nothing here needs sudo.

## 1. Start the model on the Mac

Use a separate virtual environment. The first download needs internet; transcription uses the local model.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --upgrade 'pip==26.3.1'
.venv/bin/python -m pip install '.[mac]'
MODEL_DIR="$HOME/.cache/hermes-mlx-stt/qwen3-asr-0.6b-8bit"
.venv/bin/hf download mlx-community/Qwen3-ASR-0.6B-8bit \
  --revision 89e96d92ba34aca20b3e29fb10cc284097d1219f --local-dir "$MODEL_DIR"
```

The pip step affects only this virtual environment. The first install attempt with pip 25.1.1 stopped at `Invalid version: 'music'` while resolving MLX Audio. Version 26.3.1 completed the install.

Create a dedicated token once. Keep the token file outside the repository. Transfer its contents to the Pi using your password manager or another private channel. Never use your OpenAI key.

```sh
set +x
umask 077
TOKEN_FILE="$HOME/.config/hermes-mlx-stt/token"
mkdir -p "$(dirname "$TOKEN_FILE")"
test -e "$TOKEN_FILE" || openssl rand -hex 32 > "$TOKEN_FILE"
export LOCAL_STT_TOKEN="$(cat "$TOKEN_FILE")"
.venv/bin/hermes-mlx-stt --model-dir "$MODEL_DIR" --port 8765
```

Leave this terminal open. From a second terminal, `curl --fail http://127.0.0.1:8765/health` should return `{"status":"ready"}`. The process starts listening only after loading the model. If the port is occupied, pick an unused one and change the proxy target in the next step.

## 2. Open one private route

If the Pi can't resolve the Mac, check `tailscale status` on both devices first. On an already configured device that reports Stopped, `tailscale up` resumes its saved configuration. If it asks for new settings, stop.

On the Mac, inspect `tailscale serve status` and `tailscale funnel status`. Choose an unused HTTPS port that is not exposed by Funnel. If HTTPS needs a tailnet administrator or the Pi lacks permission, stop and ask. Do not enable Funnel, change ACLs, or replace an existing route.

```sh
# Example only: use 8443 if it is free.
tailscale serve --https=8443 http://127.0.0.1:8765
```

Leave Serve in the foreground. Copy its HTTPS address, including the port. Append `/v1` and use that address in the next step.

## 3. Check one clip before changing Hermes

In a **Bash** shell on the Pi, enter the dedicated token privately and choose a short recording you may transcribe. The request keeps the token out of command arguments. It prints only the HTTP status; view the response privately if you want to check its words.

```bash
set +x
read -rsp 'Dedicated STT token: ' LOCAL_STT_TOKEN; echo
read -rp 'Private HTTPS base URL ending in /v1: ' LOCAL_STT_BASE_URL
if [[ ! $LOCAL_STT_BASE_URL =~ ^https://[a-zA-Z0-9.-]+\.ts\.net(:[0-9]+)?/v1$ || ! $LOCAL_STT_TOKEN =~ ^[[:xdigit:]]{64}$ ]]; then
  echo 'Stop: check the private Serve URL and the dedicated token.' >&2
  exit 1
fi
curl --fail --max-time 10 "${LOCAL_STT_BASE_URL%/v1}/health" || exit 1
read -rp 'Path to approved clip: ' CLIP
umask 077
OUTPUT="$(mktemp)"
printf 'Authorization: Bearer %s\n' "$LOCAL_STT_TOKEN" |
  curl -sS --max-time 90 --header @- -o "$OUTPUT" -w '%{http_code}\n' \
    -F model=qwen-local -F "file=@$CLIP" "$LOCAL_STT_BASE_URL/audio/transcriptions"
```

Expect HTTP 200 and a JSON `text` value that matches your recording. Delete the temporary response once checked: `rm -- "$OUTPUT"`. A 401 means the token differs. A 413 means the body or clip is too large; a 429 means another clip is running. An unreachable Mac needs power, a running worker and a private route. Stop here on failure.

## 4. Point the active Hermes profile at the Mac

Find the configuration **used by the running gateway**, including its profile-specific environment. Do not assume the default profile. Before editing, copy its `config.yaml` and `.env` with `cp -p` into a new private directory (mode 700). Note if either file did not exist. Merge the following keys into its existing `stt` section; leave unrelated settings alone.

```yaml
stt:
  enabled: true
  provider: openai
  language: ""
  openai:
    base_url: "${LOCAL_STT_BASE_URL}"
    api_key: "${LOCAL_STT_TOKEN}"
    model: qwen-local
    language: ""
    timeout: 90
    max_retries: 0
```

In that same profile's private `.env`, set `LOCAL_STT_BASE_URL` and `LOCAL_STT_TOKEN` to the values you tested. For example, the URL has the shape `https://MAC.TAILNET.ts.net:PORT/v1`. Set the file mode to 600. An unset variable can remain a literal `${...}` in Hermes. Verify neither field is missing, blank or unresolved. Never omit the explicit key or URL. Don't select provider `auto`, add a fallback or set a provider-wide billing key.

For automatic language detection, remove a nonempty `HERMES_LOCAL_STT_LANGUAGE` from the active profile and process environment. A request-specific plugin can still supply its own hint. This endpoint accepts an optional ISO language code, not a custom transcription prompt.

### Pass the settings to the running gateway

Hermes v1.1.2 left both placeholders unresolved in our first test. The profile's `.env` had the right values, but the process environment did not. For a **systemd user service**, use the validated values from step 3 in the same Bash shell. Check the unit name for your active profile. The example uses the default unit.

```bash
UNIT=hermes-gateway.service
systemctl --user is-active --quiet "$UNIT" || { echo 'Check the active unit.' >&2; exit 1; }
ENV_FILE="$HOME/.config/hermes-mlx-stt/service.env"
DROP_IN="$HOME/.config/systemd/user/$UNIT.d/90-hermes-mlx-stt.conf"
if [[ -e "$ENV_FILE" || -L "$ENV_FILE" || -e "$DROP_IN" || -L "$DROP_IN" ]]; then
  echo 'Files already exist. Review them privately before making changes.' >&2; exit 1
fi
umask 077
mkdir -p "$(dirname "$ENV_FILE")" "$(dirname "$DROP_IN")" || exit 1
printf 'LOCAL_STT_BASE_URL=%s\nLOCAL_STT_TOKEN=%s\n' \
  "${LOCAL_STT_BASE_URL:?}" "${LOCAL_STT_TOKEN:?}" > "$ENV_FILE" || exit 1
printf '[Service]\nEnvironmentFile="%s"\n' "$ENV_FILE" > "$DROP_IN" || exit 1
export LOCAL_STT_BASE_URL LOCAL_STT_TOKEN
```

Keep these files private. The service needs only the two STT variables. Don't import the whole profile into systemd. If you rotate the token, update the Mac token file, profile and service file, then restart the worker and gateway.

Before Hermes sends audio, run this from its checkout with the active profile environment. Set `HERMES_PYTHON` to the gateway interpreter's absolute path. This checks the v1.1.2 resolver without printing either value or making a transcription request. Stop if it fails.

```bash
"$HERMES_PYTHON" - <<'PYCHECK'
import os
from hermes_cli.config import load_config
from speech.transcription.cloud import _resolve_openai_audio_client_config
stt = load_config().get("stt") or {}
if stt.get("enabled") is not True or stt.get("provider") != "openai":
    raise SystemExit("Stop: check which Hermes profile and provider are active.")
key, url = _resolve_openai_audio_client_config()
if (key, url) != (os.environ["LOCAL_STT_TOKEN"], os.environ["LOCAL_STT_BASE_URL"]):
    raise SystemExit("Stop: Hermes resolved different STT settings.")
print("Hermes resolved the tested settings.")
PYCHECK
```

Once it passes and it is safe to interrupt the gateway, restart **only** that unit. On the Pi check what its new process inherited:

```bash
systemctl --user daemon-reload && systemctl --user restart "$UNIT" || exit 1
systemctl --user is-active --quiet "$UNIT" || exit 1
python3 - "$(systemctl --user show -p MainPID --value "$UNIT")" <<'PYENV'
import os, sys
from pathlib import Path
entries = Path("/proc", sys.argv[1], "environ").read_bytes().split(b"\0")
for name in ("LOCAL_STT_TOKEN", "LOCAL_STT_BASE_URL"):
    if os.fsencode(name + "=" + os.environ[name]) not in entries:
        raise SystemExit("Stop: the service did not inherit the tested settings.")
print("Both settings match after restart.")
PYENV
```

Leave the Mac worker and Serve running for the test. Send a voice note through the usual Hermes channel. Confirm the Mac received a request at that time and check the returned text against the recording. A health check or a direct Python call cannot confirm that final step.

## Undo

1. Restore the active profile's saved files with `cp -p`. If this install created a previously absent file, remove it only if it has no later changes. Preserve any unrelated edits made since the backup.
2. Remove only the new `90-hermes-mlx-stt.conf` and `service.env` files you created above. Run `systemctl --user daemon-reload`, restart the same gateway, and confirm its previous transcription setup works.
3. For the foreground Mac setup, stop Serve and the worker with Ctrl-C. If you made this route persistent with `--bg`, first check that the port still belongs to this worker, then run [`tailscale serve --https=PORT off`](https://tailscale.com/docs/reference/tailscale-cli/serve#disable-tailscale-serve) with that port. If you installed a LaunchAgent for the worker, unload only that agent. Check the previous Serve routes still work. Never use `tailscale serve reset` for this removal.
