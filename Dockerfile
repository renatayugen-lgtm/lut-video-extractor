FROM python:3.12-slim

# ffmpeg + ffprobe (necessários para extrair os frames)
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .

ENV PORT=10000
EXPOSE 10000

# timeout alto: download de vídeo pode demorar
CMD ["sh", "-c", "gunicorn -b 0.0.0.0:$PORT -w 2 -t 320 app:app"]
