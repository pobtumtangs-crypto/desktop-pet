# Running a TigerPet server

The server is a small FastAPI/uvicorn app (`src/tigerpet_server`) with a SQLite
file for accounts and friendships. Rooms live in memory. It needs
Python 3.11+ (or Docker) and nothing else: no external database, no cloud
service, no AI. It does not import Qt or the desktop client.

**Most people do not need this.** A playdate (Online… → Start a playdate) runs this same server
inside the app for as long as the playdate lasts; see [MULTIPLAYER.md](MULTIPLAYER.md). Run your
own only for an always-on server a group shares, for example across the internet.

**Hosting requirements:** measured on one CPU core, 8 pets in a room cost the
server roughly 2 % of a core and 50 MB; see [mp_perf_results.json](mp_perf_results.json)
and the table in the README for what was actually measured. Any small VPS (1 vCPU,
512 MB) is a reasonable starting point; we have **not** tested beyond the
numbers in that file.

## 1. Local development (this computer only)

```bash
pip install -r requirements-server.txt
PYTHONPATH=src python -m tigerpet_server --host 127.0.0.1 --port 8765
# or, after `pip install -e .[server]`:  tigerpet-server
```

Then in TigerPet: Online… → ⚙ Settings → **Advanced** → server `http://localhost:8765` →
**Connect** (the key box is for servers started with `TIGERPET_REGISTRATION_KEY`). The Online window
then offers **Start a room** and **Join room** with a room code. To try it
with two pets on one machine, run a second copy with another settings folder:
`TIGERPET_CONFIG_DIR=/tmp/pet2 python -m tigerpet --no-single-instance`.

The database goes to `data/tigerpet.db` (override with `--db` or `TIGERPET_DB`).
Plain `http` is accepted by the client only for localhost and private networks.

## 2. Docker (self-hosting)

```bash
docker build -t tigerpet-server .
docker run -d --name tigerpet --restart unless-stopped \
  -p 127.0.0.1:8765:8765 -v tigerpet-data:/data tigerpet-server
```

The image contains only the server, runs as an unprivileged user, keeps all
data in the `/data` volume, and has a `/healthz` health check. With Compose
(`docker compose up -d`) the same thing is described in `docker-compose.yml`,
with a read-only root filesystem and all Linux capabilities dropped. All
settings are environment variables; `.env.example` lists every one.

> The Dockerfile and Compose file are exercised by the `server-image` job in
> `.github/workflows/build.yml` (build, start, health check, register, restart,
> backup). They could not be run in the environment where this was written (no
> Docker daemon), so check that job's result before relying on it.

## 3. Public server with HTTPS / WSS

Players on the internet must use `https://`/`wss://`; the client refuses plain
`http` to non-private addresses. The server does not terminate TLS itself in the
normal setup. Put a reverse proxy in front:

**Easiest: the bundled Caddy profile** (automatic Let's Encrypt certificate):

```bash
cp .env.example .env          # set TIGERPET_PUBLIC_HOST=pets.example.com (a DNS name pointing at this machine)
docker compose --profile tls up -d
```

Ports 80 and 443 must be reachable from the internet. Players then use
`https://pets.example.com`.

**Your own proxy** (nginx, Caddy, Traefik, ...): forward everything to
`127.0.0.1:8765` and allow WebSocket upgrades. nginx example:

```nginx
server {
    listen 443 ssl http2;
    server_name pets.example.com;
    # ssl_certificate / ssl_certificate_key ...
    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 120s;
    }
}
```

Then run the server with `TIGERPET_TRUST_PROXY=1` (so rate limits use the real
client address from `X-Forwarded-For`) and `TIGERPET_PRODUCTION=1`. **Only set
`TRUST_PROXY` when a proxy you control is in front of the server and the
server port is not reachable any other way**; otherwise anyone can forge their
address. In production mode the server refuses to start on a public address
without TLS or `TRUST_PROXY`. Alternatively give uvicorn certificates directly:
`python -m tigerpet_server --host 0.0.0.0 --ssl-keyfile key.pem --ssl-certfile cert.pem`.

### Keep it from being a free-for-all

- `TIGERPET_REGISTRATION_KEY=somethingsecret`: new accounts then need that key
  (give it to your friends); or `TIGERPET_ALLOW_REGISTRATION=0` once everyone has
  an account. Note that, as in a playdate, the code of an open room ("anyone with the code")
  also works in place of the key: whoever starts such a room can bring friends who have no
  account yet. Wrong codes count as failed attempts per IP. To allow only the key, turn
  registration off with `TIGERPET_ALLOW_REGISTRATION=0` once your group has joined.
- `TIGERPET_MAX_USERS`, `TIGERPET_REGISTER_PER_HOUR` (per IP),
  `TIGERPET_MAX_CONNECTIONS` bound abuse. Failed sign-ins are rate-limited per IP.
- Firewall everything except 80/443; do not expose port 8765 directly.

## 4. Without Docker: systemd

```ini
# /etc/systemd/system/tigerpet.service
[Unit]
Description=TigerPet server
After=network-online.target

[Service]
User=tigerpet
WorkingDirectory=/opt/tigerpet
Environment=PYTHONPATH=/opt/tigerpet/src
Environment=TIGERPET_DB=/var/lib/tigerpet/tigerpet.db
Environment=TIGERPET_PRODUCTION=1 TIGERPET_TRUST_PROXY=1
ExecStart=/opt/tigerpet/.venv/bin/python -m tigerpet_server --host 127.0.0.1 --port 8765
Restart=on-failure
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/tigerpet
StateDirectory=tigerpet

[Install]
WantedBy=multi-user.target
```

## 5. Backup and restore

Consistent online backup (uses SQLite's backup API; safe while the server runs):

```bash
python -m tigerpet_server backup /backups/tigerpet-$(date +%F).db
# Docker:  docker exec tigerpet python -m tigerpet_server backup /data/backup.db
#          docker cp tigerpet:/data/backup.db ./
```

Restore (stop the server first):

```bash
python -m tigerpet_server restore /backups/tigerpet-2026-01-01.db --force
```

Restore checks the file is a healthy TigerPet database before replacing
anything, and keeps the old one as `<db>.before-restore-<timestamp>`. Run the
backup from cron or a systemd timer, and copy it off the machine.

## 6. Operating notes

- Rooms are in memory. Restarting the server closes them; clients reconnect and
  sign in again by themselves within seconds.
- Updating: pull the new code (or rebuild the image) and restart. The protocol
  carries a version number; clients on a different version are told.
- Logs go to stdout: uvicorn's request lines (client address, path) and startup messages. The
  server code itself does not log secrets, chat text or positions.
- Users can delete their own account and data under Online → ⚙ Settings → Delete my online data.
- Security limitations of the design are listed in [MULTIPLAYER.md](MULTIPLAYER.md).
