# syntax=docker/dockerfile:1.7
# Soundpost: adds the magnet and chip pockets that turn a figure into a Tonie.

ARG PYTHON_VERSION=3.12

# ---------------------------------------------------------------- dependencies
FROM python:${PYTHON_VERSION}-slim AS deps
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /venv \
 && /venv/bin/pip install --only-binary=:all: -r /tmp/requirements.txt \
 && find /venv -name "__pycache__" -prune -exec rm -rf {} + \
 && find /venv -type d \( -name tests -o -name test \) -path "*site-packages*" -prune -exec rm -rf {} + \
 && rm -rf /venv/lib/python*/site-packages/pip /venv/lib/python*/site-packages/pip-*

# ---------------------------------------------------------------- runtime
FROM python:${PYTHON_VERSION}-slim
ARG VERSION=dev
LABEL org.opencontainers.image.title="Soundpost" \
      org.opencontainers.image.description="Adds the magnet and chip pockets that turn a figure model into a printable Tonie, and says what to change when a model can't take them." \
      org.opencontainers.image.source="https://github.com/au12/Soundpost" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${VERSION}"

RUN apt-get update \
 && apt-get install -y --no-install-recommends tini tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=deps /venv /venv
COPY soundpost ./soundpost
COPY VERSION LICENSE ./
COPY docker/entrypoint.sh /usr/local/bin/soundpost-entrypoint
RUN chmod 0755 /usr/local/bin/soundpost-entrypoint && mkdir -p /data && chown 99:100 /data

ENV PATH=/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SOUNDPOST_VERSION=${VERSION} \
    SOUNDPOST_DATA=/data \
    PORT=8440 \
    PUID=99 \
    PGID=100 \
    UMASK=022 \
    TZ=America/New_York

EXPOSE 8440
VOLUME /data
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8440'), timeout=4)"]
ENTRYPOINT ["tini", "--", "soundpost-entrypoint"]
CMD ["python", "-m", "soundpost"]
