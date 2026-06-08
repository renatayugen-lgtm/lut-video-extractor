"""
Serviço de extração de frames de vídeo para o Gerador de LUT.

Recebe um link (YouTube, Instagram, etc.), baixa o vídeo com yt-dlp,
extrai 5 frames (10/30/50/70/90% da duração) com ffmpeg e devolve as
imagens em base64. O processamento pesado roda aqui (servidor); o site
continua leve no navegador.

Endpoints:
  GET  /health   -> teste de vida
  POST /extract  -> { url, maxWidth? } -> { frames: [dataURL...], duration }
"""
import os
import glob
import base64
import shutil
import tempfile
import subprocess
from urllib.parse import urlparse

from flask import Flask, request, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)  # libera acesso de qualquer origem (o site é estático)

# Hosts permitidos (evita uso do serviço como proxy genérico / SSRF).
ALLOWED_HOSTS = (
    "youtube.com", "youtu.be", "m.youtube.com",
    "instagram.com", "instagr.am",
    "vimeo.com",
    "tiktok.com", "vm.tiktok.com",
    "facebook.com", "fb.watch",
    "twitter.com", "x.com",
)

API_KEY = os.environ.get("API_KEY", "")              # opcional: protege o endpoint
MAX_DURATION = int(os.environ.get("MAX_DURATION", "3600"))  # cap de duração (s)
POSITIONS = [0.10, 0.30, 0.50, 0.70, 0.90]


def host_allowed(url: str) -> bool:
    h = (urlparse(url).hostname or "").lower()
    return any(h == a or h.endswith("." + a) for a in ALLOWED_HOSTS)


@app.get("/health")
def health():
    return jsonify(ok=True)


@app.post("/extract")
def extract():
    # auth opcional
    if API_KEY and request.headers.get("X-API-Key") != API_KEY:
        return jsonify(error="unauthorized"), 401

    data = request.get_json(force=True, silent=True) or {}
    url = (data.get("url") or "").strip()
    try:
        max_w = max(160, min(1920, int(data.get("maxWidth", 1280))))
    except (TypeError, ValueError):
        max_w = 1280

    if not url:
        return jsonify(error="URL ausente."), 400
    if not host_allowed(url):
        return jsonify(error="Esse site não é suportado."), 400

    tmp = tempfile.mkdtemp()
    try:
        out = os.path.join(tmp, "v.%(ext)s")
        # baixa um formato leve (<=720p) pra economizar banda/tempo
        dl = ["yt-dlp", "-f", "best[height<=720]/best",
              "-o", out, "--no-playlist", "--no-warnings",
              "--no-part", url]
        subprocess.run(dl, check=True, capture_output=True, timeout=300)

        files = glob.glob(os.path.join(tmp, "v.*"))
        if not files:
            return jsonify(error="Não consegui baixar o vídeo."), 502
        video = files[0]

        # duração via ffprobe
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", video],
            capture_output=True, text=True, timeout=60)
        try:
            dur = float(probe.stdout.strip())
        except ValueError:
            dur = 0.0
        if dur and dur > MAX_DURATION:
            return jsonify(error="Vídeo muito longo."), 400

        frames = []
        for p in POSITIONS:
            t = max(0.0, min(dur * p, max(0.0, dur - 0.1))) if dur else 0.0
            jpg = os.path.join(tmp, f"f{int(p * 100)}.jpg")
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(t), "-i", video,
                 "-frames:v", "1",
                 "-vf", f"scale='min({max_w},iw)':-2",
                 "-q:v", "3", jpg],
                check=True, capture_output=True, timeout=60)
            if os.path.exists(jpg):
                with open(jpg, "rb") as fh:
                    b64 = base64.b64encode(fh.read()).decode()
                    frames.append("data:image/jpeg;base64," + b64)

        if not frames:
            return jsonify(error="Não consegui extrair frames."), 502
        return jsonify(frames=frames, duration=dur)

    except subprocess.CalledProcessError as e:
        msg = (e.stderr.decode()[-400:] if e.stderr else "")
        # mensagem amigável p/ casos típicos (login, indisponível)
        low = msg.lower()
        if "login" in low or "sign in" in low or "private" in low:
            return jsonify(error="Esse vídeo exige login/é privado.", detail=msg), 502
        return jsonify(error="Falha ao processar o vídeo.", detail=msg), 502
    except subprocess.TimeoutExpired:
        return jsonify(error="Tempo esgotado ao processar o vídeo."), 504
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))
