"""Run with the models downloaded (the first run fetches about 250 MB): python test_chirp.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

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


def multipart(audio):
    edge = "----chirp"
    parts = [f'--{edge}\r\nContent-Disposition: form-data; name="language"\r\n\r\nfr\r\n'.encode(), f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="voice.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode(), audio, f"\r\n--{edge}--\r\n".encode()]
    return b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={edge}"}


try:
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    print("1. sans jeton:", request("/v1/voices", token="")[0], "| mauvais jeton:", request("/v1/voices", token="x")[0], "| /health libre:", urllib.request.urlopen(base + "/health").status)
    voices = json.loads(request("/v1/voices")[1])
    print("2. voix:", [v["id"] for v in voices["voices"]])
    phrase = "Bonjour ! J'ai regardé ton agenda : tu as deux rendez-vous aujourd'hui, le premier à neuf heures trente."
    for voice in ["kokoro:ff_siwis", "piper:pierre", "tom", "alloy"]:
        t = time.time()
        status, audio, headers = request("/v1/audio/speech", json.dumps({"input": phrase, "voice": voice}).encode(), {"Content-Type": "application/json"})
        body, head = multipart(audio)
        s2, text, _ = request("/v1/audio/transcriptions", body, head)
        print(f"3. {voice}: {status} {headers['Content-Type']} {len(audio) // 1024} Ko en {time.time() - t:.1f}s | relu par Whisper: {json.loads(text)['text']}")
    print("4. chargés:", json.loads(urllib.request.urlopen(base + "/health").read())["loaded"])
    print("5. texte vide:", request("/v1/audio/speech", b'{"input": ""}', {"Content-Type": "application/json"})[0], "| JSON cassé:", request("/v1/audio/speech", b"{", {})[0], "| sans fichier:", request("/v1/audio/transcriptions", *multipart(b"")[:1], {"Content-Type": "multipart/form-data; boundary=x"})[0])
    time.sleep(55)
    print("6. après 55 s sans parler, déchargés:", json.loads(urllib.request.urlopen(base + "/health").read())["loaded"] == [])
finally:
    server.terminate()
