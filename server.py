#!/usr/bin/env python3
"""Pokko Chirp: a voice for your Poks, and ears.

A small server that speaks and listens, with the same API as OpenAI's audio endpoints, so any
app that knows that API can use it. Models are fetched on first use, loaded only while needed and
dropped again after a few idle minutes: when nobody talks, Chirp costs almost nothing.
"""

import bisect
import ctypes
import email.parser
import email.policy
import gc
import hmac
import io
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DIR = Path(os.environ.get("CHIRP_DIR", Path.home() / ".cache" / "pokko-chirp"))
LISTEN = os.environ.get("CHIRP_LISTEN", "127.0.0.1:8000")
TOKEN = os.environ.get("CHIRP_TOKEN", "")
WHISPER = os.environ.get("CHIRP_WHISPER", "small")
IDLE = int(os.environ.get("CHIRP_IDLE", "300"))
MAX_BODY = 25 * 1024 * 1024
MAX_TEXT = 4000

KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/"

# id -> label, language, engine, and what it needs. The first one is the default.
VOICES = {
    "kokoro:ff_siwis": {"label": "Siwis (Kokoro)", "lang": "fr", "engine": "kokoro", "voice": "ff_siwis"},
    "piper:jessica": {"label": "Jessica (Piper)", "lang": "fr", "engine": "piper", "model": "upmc/medium/fr_FR-upmc-medium", "speaker": 0},
    "piper:pierre": {"label": "Pierre (Piper)", "lang": "fr", "engine": "piper", "model": "upmc/medium/fr_FR-upmc-medium", "speaker": 1},
    "piper:tom": {"label": "Tom (Piper)", "lang": "fr", "engine": "piper", "model": "tom/medium/fr_FR-tom-medium", "speaker": None},
    "piper:siwis": {"label": "Siwis (Piper)", "lang": "fr", "engine": "piper", "model": "siwis/medium/fr_FR-siwis-medium", "speaker": None},
    "kokoro:af_heart": {"label": "Heart (Kokoro, US)", "lang": "en", "engine": "kokoro", "voice": "af_heart"},
    "kokoro:am_michael": {"label": "Michael (Kokoro, US)", "lang": "en", "engine": "kokoro", "voice": "am_michael"},
    "kokoro:bf_emma": {"label": "Emma (Kokoro, UK)", "lang": "en", "engine": "kokoro", "voice": "bf_emma"},
    "kokoro:bm_george": {"label": "George (Kokoro, UK)", "lang": "en", "engine": "kokoro", "voice": "bm_george"},
}
DEFAULT = "kokoro:ff_siwis"
# The first letter of a Kokoro voice is its accent.
ACCENTS = {"f": "fr-fr", "a": "en-us", "b": "en-gb"}


def log(*parts):
    print(time.strftime("%H:%M:%S"), *parts, file=sys.stderr, flush=True)


def resolve_voice(name):
    """Accepts a full id, a short name (« pierre ») or anything else (OpenAI's « alloy »): then the default."""
    name = (name or "").strip().lower()
    if name in VOICES:
        return name
    for key in VOICES:
        if key.split(":", 1)[1].endswith(name) and name:
            return key
    return DEFAULT


def fetch(url, target):
    """Downloads a model once, without leaving half a file behind."""
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    log("downloading", target.name)
    partial = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as response, open(partial, "wb") as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)
        size = response.headers.get("Content-Length")
        if size and out.tell() != int(size):
            raise OSError(f"the download of {target.name} was cut short, try again")
    partial.rename(target)
    return target


def memory():
    """What this machine, or the limit of this container, leaves us, in bytes."""
    sizes = []
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            sizes.append(int(Path(path).read_text()))
        except (OSError, ValueError):
            pass  # no such file, or « max »: no limit
    try:
        sizes.append(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, ValueError, OSError):
        pass  # Windows
    return min(sizes, default=1 << 40)


def give_back():
    """Python and the C library keep what they free, hundreds of MB here, unless asked to return it."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass  # not on Linux


class Models:
    """What is loaded right now, and for how long it has been idle."""

    def __init__(self):
        self.lock = threading.Lock()
        self.loaded = {}  # name -> [object, last used]
        # A voice and two sizes of Whisper need about 1.5 GB together: with less than 3 GB, one at a time.
        self.single = memory() < 3 << 30
        self.work = threading.Lock()  # one synthesis or transcription at a time: a CPU does not go faster with two

    def get(self, name, load):
        with self.lock:
            if name not in self.loaded:
                if self.single and self.loaded:
                    self.loaded.clear()
                    give_back()
                log("loading", name)
                self.loaded[name] = [load(), 0]
            self.loaded[name][1] = time.time()
            return self.loaded[name][0]

    def touch(self, name):
        with self.lock:
            if name in self.loaded:
                self.loaded[name][1] = time.time()

    def reap(self):
        while True:
            time.sleep(15)
            with self.lock:
                idle = [n for n, (_, used) in self.loaded.items() if time.time() - used > IDLE]
                for name in idle:
                    log("unloading", name, "(idle)")
                    del self.loaded[name]
                if idle:
                    give_back()


models = Models()


def pcm(samples):
    import numpy

    return (numpy.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()


def wav(data, rate):
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(data)
    return out.getvalue()


def heard(text):
    """About how long a text is once read aloud: in « 1789 », each digit is a word."""
    return len(text) + 4 * sum(c.isdigit() for c in text)


def pieces(text, size=280):
    """Short stretches, cut at the end of a sentence: models read them better than a wall of text."""
    sentences = re.split(r"(?<=[.!?…])\s+", re.sub(r"\s+", " ", text).strip())
    out, current = [], ""
    for sentence in sentences:
        while heard(sentence) > size:
            most = bisect.bisect_right(range(len(sentence)), size, key=lambda n: heard(sentence[:n])) - 1
            cut = sentence.rfind(" ", 0, most)
            cut = cut if cut > 0 else most  # not a single space: cut anyway
            out.append(sentence[:cut])
            sentence = sentence[cut:].strip()
        if current and heard(current) + heard(sentence) + 1 > size:
            out.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return out + ([current] if current else [])


class Gone(Exception):
    """Whoever asked has hung up."""


def speak(text, voice_id, speed, check=lambda: None):
    """`check` is called before each piece, and raises Gone when nobody waits for the rest."""
    spec = VOICES[voice_id]
    with models.work:
        check()
        if spec["engine"] == "kokoro":
            from kokoro_onnx import Kokoro

            kokoro = models.get("kokoro", lambda: Kokoro(str(fetch(KOKORO + "kokoro-v1.0.int8.onnx", DIR / "kokoro.onnx")), str(fetch(KOKORO + "voices-v1.0.bin", DIR / "kokoro-voices.bin"))))
            chunks, rate = [], 24000
            for part in pieces(text):
                check()
                samples, rate = kokoro.create(part, voice=spec["voice"], speed=speed, lang=ACCENTS[spec["voice"][0]])
                chunks.append(pcm(samples))
            models.touch("kokoro")
            return wav(b"".join(chunks), rate)
        from piper import PiperVoice, SynthesisConfig

        name = spec["model"].rsplit("/", 1)[1]

        def load():
            fetch(f"{PIPER}{spec['model']}.onnx.json", DIR / f"{name}.onnx.json")
            return PiperVoice.load(str(fetch(f"{PIPER}{spec['model']}.onnx", DIR / f"{name}.onnx")))

        piper = models.get(f"piper:{name}", load)
        config = SynthesisConfig(speaker_id=spec["speaker"], length_scale=1 / speed, sentence_silence=0.15)
        out = io.BytesIO()
        with wave.open(out, "wb") as file:
            # Short pieces, one at a time: the memory Piper takes grows with the longest sentence it is given.
            for number, part in enumerate(pieces(text, 150)):
                check()
                if number:
                    file.writeframes(bytes(2 * int(piper.config.sample_rate * 0.15)))
                piper.synthesize_wav(part, file, syn_config=config, set_wav_format=not number)
        models.touch(f"piper:{name}")
        return out.getvalue()


def listen(audio, language, prompt=None, quick=False, check=lambda: None):
    from faster_whisper import WhisperModel

    with models.work:
        check()
        # "quick" only has to spot a wake phrase while the person is still talking: a small, fast model.
        name, size = ("whisper-quick", "base") if quick else ("whisper", WHISPER)
        whisper = models.get(name, lambda: WhisperModel(size, device="cpu", compute_type="int8", download_root=str(DIR / "whisper")))
        with tempfile.NamedTemporaryFile(suffix=".audio") as file:
            file.write(audio)
            file.flush()
            # The prompt is the OpenAI field: names and words the speaker is likely to use.
            segments, _ = whisper.transcribe(file.name, language=language or None, beam_size=1 if quick else 5, vad_filter=True,
                                             condition_on_previous_text=False, initial_prompt=(prompt or "")[:600] or None)
            text = " ".join(s.text.strip() for s in segments).strip()
        models.touch(name)
        return text


def form(content_type, body):
    """The fields and the file of a multipart/form-data request."""
    message = email.parser.BytesParser(policy=email.policy.default).parsebytes(b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body)
    fields, file = {}, None
    for part in message.iter_parts() if message.is_multipart() else []:
        name = part.get_param("name", header="content-disposition")
        if part.get_filename():
            file = part.get_payload(decode=True)
        elif name:
            fields[name] = part.get_content().strip()
    return fields, file


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        given = self.headers.get("Authorization", "").removeprefix("Bearer ")
        return not TOKEN or hmac.compare_digest(given.encode(), TOKEN.encode())

    def body(self):
        """What was sent, or None once the refusal is answered. A refused body is read all the same:
        left there, it would be taken for the next request of the same connection."""
        size = self.headers.get("Content-Length") or "0"
        if not size.isdecimal() or "Transfer-Encoding" in self.headers:
            self.close_connection = True
            return self.send(411, {"error": "a valid Content-Length is needed"})
        left = int(size)
        if self.allowed() and left <= MAX_BODY:
            return self.rfile.read(left)
        while left > 0 and (chunk := self.rfile.read(min(left, 1 << 16))):
            left -= len(chunk)
        if self.allowed():
            return self.send(413, {"error": "too large"})
        return self.send(401, {"error": "wrong or missing token"})

    def check(self):
        """A CPU does one thing at a time: what nobody waits for any more would only delay the others."""
        try:
            if self.connection.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT):
                return
        except BlockingIOError:
            return  # still there, silent
        except OSError:
            pass
        raise Gone

    def do_GET(self):
        if self.path == "/health":
            return self.send(200, {"ok": True, "loaded": sorted(models.loaded)})
        if not self.allowed():
            return self.send(401, {"error": "wrong or missing token"})
        if self.path in ("/v1/voices", "/voices"):
            return self.send(200, {"voices": [{"id": key, "label": v["label"], "lang": v["lang"]} for key, v in VOICES.items()], "default": DEFAULT})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        body = self.body()
        if body is None:
            return
        try:
            if self.path == "/v1/audio/speech":
                data = json.loads(body)
                text = str(data.get("input", "")).strip()
                if not text or len(text) > MAX_TEXT:
                    return self.send(400, {"error": f"input must be 1 to {MAX_TEXT} characters"})
                speed = min(1.6, max(0.6, float(data.get("speed") or 1.0)))
                return self.send(200, speak(text, resolve_voice(data.get("voice")), speed, self.check), "audio/wav")
            if self.path == "/v1/audio/transcriptions":
                fields, audio = form(self.headers.get("Content-Type", ""), body)
                if not audio:
                    return self.send(400, {"error": "missing file"})
                return self.send(200, {"text": listen(audio, fields.get("language"), fields.get("prompt"), fields.get("quick") == "1", self.check)})
        except Gone:
            self.close_connection = True
            return
        except (ValueError, KeyError, json.JSONDecodeError) as error:
            return self.send(400, {"error": str(error)})
        except Exception as error:  # a broken model must not take the server down
            log("error:", repr(error))
            return self.send(500, {"error": "the voice engine failed: " + str(error)[:200]})
        self.send(404, {"error": "not found"})


def main():
    host, port = LISTEN.rsplit(":", 1)
    DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=models.reap, daemon=True).start()
    log(f"Pokko Chirp on http://{LISTEN}  models in {DIR}  models unload after {IDLE}s idle")
    ThreadingHTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
