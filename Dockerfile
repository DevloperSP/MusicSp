FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Install FFmpeg, Node.js, Git, and TLS certs cleanly across amd64/arm64
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg git ca-certificates nodejs \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --prefer-binary -U pip setuptools wheel \
    && pip install --no-cache-dir --prefer-binary -U -r requirements.txt \
    && python -c "from pytgcalls import PyTgCalls; from pytgcalls.filters import chat_update, stream_end; import ntgcalls, kuricrypt, six, motor, aiohttp, yt_dlp, uvloop"

COPY . /app/

CMD ["bash", "start"]
