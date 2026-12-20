<p align="center">
  <img src="docs/banner.png" alt="Pokko Chirp: a voice for your Poks, and ears" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MITNC--1.0-18181c?style=flat-square&labelColor=35353b" alt="MITNC-1.0 license"></a>
  <img src="https://img.shields.io/badge/Python-stdlib%20server-18181c?style=flat-square&labelColor=35353b" alt="Python">
  <img src="https://img.shields.io/badge/GPU-not%20needed-18181c?style=flat-square&labelColor=35353b" alt="No GPU needed">
  <img src="https://img.shields.io/badge/status-early-18181c?style=flat-square&labelColor=35353b" alt="Early stage">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#voices">Voices</a> ·
  <a href="#api">API</a> ·
  <a href="#settings">Settings</a>
</p>

---

**Chirp** lets your [Poks](https://github.com/open-pokko/open-pokko) speak French and English out loud and understand when you talk to them. It is free, it runs on your own machine, and nothing is sent to anyone.

It is a small server with the same API as OpenAI's audio endpoints, so anything that knows that API can use it, not only Open-Pokko.

| | |
|---|---|
| Idle | about 30 MB of memory (Docker image: 870 MB on disk) |
| While talking | up to 2.3 GB with several voices and both hearing models loaded, freed after 5 idle minutes |
| First start | downloads the models it needs (about 120 MB for Kokoro, 80 MB per Piper voice, 480 MB for hearing, 150 MB for the wake phrase) |
| Speed on a modest laptop CPU | Piper: much faster than real time. Kokoro: about 3x faster than real time |

## Quick start

With Docker:

```sh
docker compose up -d
```

Or the ready-made image, without cloning anything:

```sh
docker run -d --name chirp --restart unless-stopped -p 127.0.0.1:8000:8000 -v chirp-models:/models ghcr.io/open-pokko/chirp
```

Without Docker:

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python server.py
```

Then in Open-Pokko: **Settings → Voice**, address `http://127.0.0.1:8000/v1`. The microphone button appears in every chat, reading aloud is in its **…** menu, and each Pok gets its own voice in its settings.

> [!IMPORTANT]
> Open-Pokko runs in Docker too? `127.0.0.1` is then its own container. Put both on the same network once, and use **`http://chirp:8000/v1`** instead:
>
> ```sh
> docker network connect --alias chirp open-pokko_default chirp-chirp-1
> ```

## Voices

| Voice | Engine | |
|---|---|---|
| `kokoro:ff_siwis` | Kokoro | the most natural, the default |
| `piper:jessica`, `piper:pierre` | Piper | one woman, one man |
| `piper:tom` | Piper | a man |
| `piper:siwis` | Piper | lighter than Kokoro's |
| `kokoro:af_heart`, `kokoro:am_michael` | Kokoro | English, US: a woman, a man |
| `kokoro:bf_emma`, `kokoro:bm_george` | Kokoro | English, UK: a woman, a man |

The others speak French. In Open-Pokko, a Pok without a chosen voice gets one in your language.

Give your Poks different voices and you can tell them apart with your eyes closed.

Hearing uses [Whisper](https://github.com/SYSTRAN/faster-whisper) (`small` by default). Send the names you use in the `prompt` field and they are spelled right. With `quick=1` the `base` model answers much faster, which is enough to spot a wake phrase.

## API

| | |
|---|---|
| `POST /v1/audio/speech` | `{"input": "Bonjour", "voice": "piper:pierre", "speed": 1.0}` returns a WAV |
| `POST /v1/audio/transcriptions` | multipart with `file` and optional `language`, returns `{"text": "…"}` |
| `GET /v1/voices` | the voices above |
| `GET /health` | what is loaded right now |

An unknown voice name (“alloy”) falls back to the default, so apps written for OpenAI work as they are.

## Settings

| Variable | Default | |
|---|---|---|
| `CHIRP_LISTEN` | `127.0.0.1:8000` | address and port |
| `CHIRP_TOKEN` | none | a password, sent as `Authorization: Bearer …` |
| `CHIRP_DIR` | `~/.cache/pokko-chirp` | where models are kept |
| `CHIRP_WHISPER` | `small` | `tiny`, `base`, `small`, `turbo` |
| `CHIRP_IDLE` | `300` | seconds before an unused model is unloaded |

There is no HTTPS here: to reach it from outside, use a reverse proxy or a VPN. Set a `CHIRP_TOKEN` if the port is open to your network.

### Choosing the hearing model

Measured on a 12-core CPU with 14 short French sentences spoken by synthetic voices, with background noise. A real microphone and voice will give other numbers; the order should hold.

| Model | Wrong words | Time per sentence | RAM |
|---|---|---|---|
| `base` | 28.5 % (no vocabulary, greedy) | 0.6 s | 380 MB |
| `small` (default) | 8.8 % | 1.7 s | 680 MB |
| `turbo` | 4.4 % | 6.6 s | 1.7 GB |

## Development

```sh
python test_chirp.py     # starts a server, checks every voice by listening to it with Whisper
```

## Contributing

Issues and pull requests are welcome: start with the [guide](https://github.com/open-pokko/.github/blob/main/CONTRIBUTING.md). Found a security problem? [Report it privately](https://github.com/open-pokko/.github/blob/main/SECURITY.md).

## Credits

[MITNC-1.0](LICENSE): MIT-style terms for everyone except Anthropic, PBC. It is source-available, not an OSI-approved open source license. Third-party code keeps its own license, and versions published before this change stay under MIT. The voices are the work of their authors: [Kokoro](https://github.com/hexgrad/kokoro) (Apache 2.0) and [Piper voices](https://huggingface.co/rhasspy/piper-voices) (see each voice's card).
