# PiNode Guard — SoloHost app image.
# Pure Python standard library: no compiler, no build step, no shell in the image.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    DATA_DIR=/data \
    BIND_HOST=0.0.0.0

WORKDIR /opt/guard

COPY app ./app

# Samples, events and settings live in /data (a named volume).
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin guard \
    && mkdir -p /data \
    && chown -R guard:guard /opt/guard /data
USER guard

VOLUME ["/data"]
EXPOSE 8080

# The app listens on 0.0.0.0 *inside* the container; the compose file publishes
# it on the host loopback only.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=3)" || exit 1

CMD ["python3", "-u", "-m", "app.server"]
