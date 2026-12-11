# Pokko Chirp

**A voice for your [Poks](https://github.com/open-pokko/open-pokko), and ears.** They speak French out loud and understand when you talk to them. Free, and nothing leaves your machine.

Chirp is a small server with the same API as OpenAI's audio endpoints, so anything that knows that API can use it, not only Open-Pokko.

| | |
|---|---|
| Idle | about 30 MB of memory (Docker image: 870 MB on disk) |
| While talking | 400 to 700 MB, freed after 5 idle minutes |
| First start | downloads the models it needs (about 100 MB per voice engine and 150 MB for hearing) |
| Speed (a modest laptop CPU) | Piper: faster than real time by far. Kokoro: about 3x faster than real time |

## Voices

| Voice | Engine | |
|---|---|---|
| `kokoro:ff_siwis` | Kokoro | the most natural, the default |
| `piper:jessica`, `piper:pierre` | Piper | one woman, one man |
| `piper:tom` | Piper | a man |
| `piper:siwis` | Piper | lighter than Kokoro's |

Give your Poks different voices and you can tell them apart with your eyes closed.

Hearing uses [Whisper](https://github.com/SYSTRAN/faster-whisper) (`base` by default, set `CHIRP_WHISPER=tiny` to go lighter).

## Run it

With Docker:

```sh
docker compose up -d
```

Without:

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python server.py
```

Then in Open-Pokko: **Réglages → Voix**, address `http://127.0.0.1:8000/v1`.

## API

| | |
|---|---|
| `POST /v1/audio/speech` | `{"input": "Bonjour", "voice": "piper:pierre", "speed": 1.0}` returns a WAV |
| `POST /v1/audio/transcriptions` | multipart with `file` and optional `language`, returns `{"text": "…"}` |
| `GET /v1/voices` | the voices above |
| `GET /health` | what is loaded right now |

An unknown voice name (« alloy ») falls back to the default, so apps written for OpenAI work as they are.

## Settings

| Variable | Default | |
|---|---|---|
| `CHIRP_LISTEN` | `127.0.0.1:8000` | address and port |
| `CHIRP_TOKEN` | none | a password, sent as `Authorization: Bearer …` |
| `CHIRP_DIR` | `~/.cache/pokko-chirp` | where models are kept |
| `CHIRP_WHISPER` | `base` | `tiny`, `base`, `small` |
| `CHIRP_IDLE` | `300` | seconds before an unused model is unloaded |

There is no HTTPS here: to reach it from outside, use a reverse proxy or a VPN.

MIT license. The voices are the work of their authors: [Kokoro](https://github.com/hexgrad/kokoro) (Apache 2.0) and [Piper voices](https://huggingface.co/rhasspy/piper-voices) (see each voice's card).
