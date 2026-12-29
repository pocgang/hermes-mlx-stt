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

On the Mac, inspect `tailscale serve status` and `tailscale funnel status`. Choose an unused HTTPS port that is not exposed by Funnel. If HTTPS needs a tailnet administrator or the Pi lacks permission, stop and ask. Do not enable Funnel, change ACLs, or replace an existing route.

```sh
# Example only: use 8443 if it is free.
tailscale serve --https=8443 http://127.0.0.1:8765
```

Leave Serve in the foreground. Copy the HTTPS address it prints, including its port. On the Pi set `LOCAL_STT_BASE_URL` to that exact address with `/v1` appended. Verify the host and port match the Serve output. From the Pi, `curl --fail "${LOCAL_STT_BASE_URL%/v1}/health"` must return `ready`. This only tests the route.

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
read -rp 'Path to approved clip: ' CLIP
umask 077
OUTPUT="$(mktemp)"
printf 'Authorization: Bearer %s\n' "$LOCAL_STT_TOKEN" |
  curl -sS --max-time 90 --header @- -o "$OUTPUT" -w '%{http_code}\n' \
    -F model=qwen-local -F "file=@$CLIP" "$LOCAL_STT_BASE_URL/audio/transcriptions"
```

Expect HTTP 200 and a JSON `text` value that matches your recording. Delete the temporary response once checked: `rm -- "$OUTPUT"`. A 401 means the token differs. A 413 means the body or clip is too large; a 429 means another clip is running. An unreachable Mac needs power, a running worker and a private route. Stop here on failure.

## 4. Point the active Hermes profile at the Mac

Find the configuration **used by the running gateway**, including its profile-specific environment. Do not assume the default profile. Back up that profile's config and environment privately with their existing permissions. Merge the following keys into its existing `stt` section; leave unrelated settings alone.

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

Restart **only** that profile's gateway with its usual service manager when it is safe to interrupt. Send a fresh voice note through Hermes. Check its transcript, including a name or number. Seeing a healthy Mac or receiving HTTP 200 in step 3 does not prove that the gateway used this route.

## Undo

Restore the two saved profile files, then restart the same gateway. Stop the foreground Serve command and the Mac worker with Ctrl-C in their terminals. Verify `tailscale serve status` matches the previous output and the other routes still work. Do not reset the entire Serve configuration. If you shared the dedicated token beyond these devices, rotate it on both ends.
