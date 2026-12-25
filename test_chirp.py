"""Run with the models downloaded (the first run fetches about 250 MB): python test_chirp.py"""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import server as chirp

# What needs no model.
cut = chirp.pieces("x" * 600)
assert "".join(cut) == "x" * 600 and max(map(len, cut)) <= 280, f"a text without spaces must be cut too: {[len(p) for p in cut]}"
cut = chirp.pieces("1234567890 " * 100)
assert max(map(len, cut)) <= 60, f"numbers are long to say, the pieces must be shorter: {[len(p) for p in cut]}"


class HangsUp(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "1000")
        self.end_headers()
        self.wfile.write(b"half")


downloads = HTTPServer(("127.0.0.1", 0), HangsUp)
threading.Thread(target=downloads.serve_forever, daemon=True).start()
model = Path(tempfile.mkdtemp()) / "model.onnx"
try:
    chirp.fetch(f"http://127.0.0.1:{downloads.server_port}/", model)
except OSError:
    pass
assert not model.exists(), "half a model must not be taken for a whole one"

models = chirp.Models()
models.single = True
models.get("voice", object), models.get("ears", object)
assert list(models.loaded) == ["ears"], f"when memory is short, one model at a time: {list(models.loaded)}"

PORT = 8765
folder = os.environ.get("CHIRP_DIR") or tempfile.mkdtemp()
env = {**os.environ, "CHIRP_DIR": folder, "CHIRP_LISTEN": f"127.0.0.1:{PORT}", "CHIRP_TOKEN": "secret-token-123", "CHIRP_IDLE": "20"}
server = subprocess.Popen([sys.executable, "server.py"], env=env, stderr=subprocess.PIPE, text=True)
base = f"http://127.0.0.1:{PORT}"


def request(path, data=None, headers=None, token="secret-token-123"):
    req = urllib.request.Request(base + path, data=data, headers={"Authorization": f"Bearer {token}", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=300) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers


def memory(what):
    """VmRSS, what the server holds now, or VmHWM, the most it ever held, in MB."""
    with open(f"/proc/{server.pid}/status") as file:
        return next(int(line.split()[1]) // 1024 for line in file if line.startswith(what))


def multipart(audio, language="fr"):
    edge = "----chirp"
    parts = [f'--{edge}\r\nContent-Disposition: form-data; name="language"\r\n\r\n{language}\r\n'.encode(), f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="voice.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode(), audio, f"\r\n--{edge}--\r\n".encode()]
    return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={edge}"}


try:
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    assert request("/v1/voices", token="")[0] == 401, "a request without the password must be refused"
    assert request("/v1/voices", token="x")[0] == 401, "a wrong password must be refused"
    assert urllib.request.urlopen(base + "/health").status == 200, "/health needs no password"
    # A refusal must not spoil what comes next on the same connection.
    same = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    for what, token, size, expected in (("a wrong password", "x", 100, 401), ("too large", "secret-token-123", chirp.MAX_BODY + 1, 413)):
        same.request("POST", "/v1/audio/speech", b"x" * size, {"Authorization": f"Bearer {token}"})
        response = same.getresponse()
        assert response.status == expected and response.read(), f"{what}: {response.status}"
        same.request("GET", "/health")
        response = same.getresponse()
        assert response.status == 200 and response.read(), f"after {what}: {response.status}"
    same.close()
    voices = [v["id"] for v in json.loads(request("/v1/voices")[1])["voices"]]
    assert "kokoro:ff_siwis" in voices, voices

    # A long list without a single full stop: Docker gives Chirp 1 GB, it must not need three.
    status, audio, _ = request("/v1/audio/speech", json.dumps({"input": ("pommes poires bananes tomates " * 41)[:1200], "voice": "tom"}).encode())
    print(f"a long list: {len(audio) // 1024} KB, {memory('VmHWM')} MB at most", flush=True)
    assert status == 200 and memory("VmHWM") < 800, f"{status}, {memory('VmHWM')} MB"

    # Three people ask for minutes of reading and leave: the next one must not wait for all of it.
    long = json.dumps({"input": "Voici une phrase assez longue pour prendre du temps. " * 70, "voice": "kokoro:ff_siwis"}).encode()
    for _ in range(3):
        leaving = http.client.HTTPConnection("127.0.0.1", PORT)
        leaving.request("POST", "/v1/audio/speech", long, {"Authorization": "Bearer secret-token-123"})
        time.sleep(0.5)
        leaving.close()
    t = time.time()
    status = request("/v1/audio/speech", b'{"input": "Bonjour.", "voice": "tom"}')[0]
    print(f"after three people left: {time.time() - t:.1f}s", flush=True)
    assert status == 200 and time.time() - t < 45, f"{status}, {time.time() - t:.0f}s of waiting for people who left"

    # Each voice says a sentence, and Whisper must hear it. An unknown voice falls back to the default one.
    phrase = "Bonjour ! J'ai regardé ton agenda : tu as deux rendez-vous aujourd'hui, le premier à neuf heures trente."
    english = "Hello! I had a look at your agenda: you have two meetings today, the first one at half past nine."
    for voice in ["kokoro:ff_siwis", "piper:pierre", "tom", "alloy", "kokoro:af_heart", "george"]:
        language = "en" if voice in ("kokoro:af_heart", "george") else "fr"
        t = time.time()
        status, audio, headers = request("/v1/audio/speech", json.dumps({"input": english if language == "en" else phrase, "voice": voice}).encode(), {"Content-Type": "application/json"})
        assert status == 200 and len(audio) > 10_000, f"{voice}: {status} {audio[:200]}"
        body, head = multipart(audio, language)
        status, text, _ = request("/v1/audio/transcriptions", body, head)
        heard = json.loads(text).get("text", "")
        print(f"{voice}: {headers['Content-Type']}, {len(audio) // 1024} KB in {time.time() - t:.1f}s, heard: {heard}", flush=True)
        assert status == 200 and "agenda" in heard.lower(), f"{voice}: {status} {text[:200]}"
    assert json.loads(urllib.request.urlopen(base + "/health").read())["loaded"], "the models should still be loaded"

    for what, status in {
        "empty text": request("/v1/audio/speech", b'{"input": ""}', {"Content-Type": "application/json"})[0],
        "broken JSON": request("/v1/audio/speech", b"{", {})[0],
        "no file": request("/v1/audio/transcriptions", *multipart(b"")[:1], {"Content-Type": "multipart/form-data; boundary=x"})[0],
    }.items():
        assert 400 <= status < 500, f"{what}: {status}"

    # Dropped after 20 idle seconds, at the server's next round, and the memory follows. Asking /health does not count as using them.
    loaded = lambda: json.loads(urllib.request.urlopen(base + "/health").read())["loaded"]
    t = time.time()
    while (loaded() or memory("VmRSS") >= 450) and time.time() - t < 55:
        time.sleep(1)
    assert loaded() == [], "idle models must be dropped"
    print(f"idle again after {time.time() - t:.0f}s: {memory('VmRSS')} MB", flush=True)
    assert memory("VmRSS") < 450, f"the memory must be given back too: {memory('VmRSS')} MB"
    print("All good")
finally:
    server.terminate()
