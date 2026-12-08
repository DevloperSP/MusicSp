
FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Install system dependencies (ffmpeg, git, certs)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg git ca-certificates \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --prefer-binary -U pip \
    && pip install --no-cache-dir --prefer-binary -U -r requirements.txt

COPY . /app/

CMD ["bash", "start"]
