# TigerPet multiplayer server. Only the server and the shared protocol package are installed:
# no Qt, no desktop client.
#
#   docker build -t tigerpet-server .
#   docker run -p 127.0.0.1:8765:8765 -v tigerpet-data:/data tigerpet-server
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    TIGERPET_DB=/data/tigerpet.db \
    TIGERPET_HOST=0.0.0.0 \
    TIGERPET_PORT=8765

WORKDIR /app
COPY requirements-server.txt ./
RUN pip install --no-cache-dir -r requirements-server.txt

COPY src/tigerpet_net ./src/tigerpet_net
COPY src/tigerpet_server ./src/tigerpet_server

RUN useradd --system --uid 10001 --home-dir /data tigerpet \
    && mkdir -p /data && chown tigerpet /data
USER tigerpet
VOLUME /data
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('TIGERPET_PORT','8765'), timeout=3).read()" || exit 1

CMD ["python", "-m", "tigerpet_server"]
