"""The FastAPI application: /v1/register, /v1/ws, /healthz."""

from __future__ import annotations

import contextlib
import hmac
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse, PlainTextResponse

from tigerpet_net.protocol import PROTOCOL_VERSION, ProtocolError, clean_name, skin_id
from tigerpet_server import __version__
from tigerpet_server.config import ServerConfig
from tigerpet_server.db import Database
from tigerpet_server.hub import Hub

log = logging.getLogger("tigerpet.server")
MAX_BODY = 1024


def client_ip(request_or_ws, trust_proxy: bool) -> str:
    if trust_proxy:
        forwarded = request_or_ws.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    client = request_or_ws.client
    return client.host if client else "unknown"


def create_app(cfg: ServerConfig | None = None, db: Database | None = None) -> FastAPI:
    cfg = cfg or ServerConfig.from_env()
    db = db or Database(cfg.db_path)
    hub = Hub(cfg, db)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        await hub.start()
        yield
        await hub.stop()
        db.close()

    app = FastAPI(title="TigerPet server", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)  # no public API explorer
    app.state.hub, app.state.db, app.state.cfg = hub, db, cfg

    @app.get("/healthz", response_class=PlainTextResponse)
    async def healthz():
        return "ok"

    @app.get("/v1/info")
    async def info():
        return {"name": "tigerpet", "version": __version__, "protocol": PROTOCOL_VERSION,
                "registration": cfg.allow_registration,
                "needs_key": bool(cfg.registration_key)}

    @app.post("/v1/register")
    async def register(request: Request):
        ip = client_ip(request, cfg.trust_proxy)
        if not cfg.allow_registration:
            raise HTTPException(403, "registration is closed")
        if not hub.register_hits.allow(ip):
            raise HTTPException(429, "too many sign-ups from this address; try again later")
        body = await request.body()
        if len(body) > MAX_BODY:
            raise HTTPException(413, "request too large")
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            raise HTTPException(400, "expected a JSON object") from None
        if cfg.registration_key:
            # a private server: either its key, or (a playdate) the code of a room anyone with the code may join
            if hub.auth_fail.blocked(ip):
                raise HTTPException(429, "too many wrong codes from this address; try again later")
            given = str(data.get("key", ""))
            key_ok = bool(given) and hmac.compare_digest(given.encode(), cfg.registration_key.encode())
            if not key_ok and hub.room_by_code(data.get("code")) is None:
                hub.auth_fail.hit(ip)
                raise HTTPException(403, "this playdate needs its code")
        if db.user_count() >= cfg.max_users:
            raise HTTPException(503, "this server is full")
        try:
            skin = skin_id(data.get("skin", "white_tiger"))
        except ProtocolError:
            skin = "white_tiger"
        user, secret = db.create_user(clean_name(data.get("name"), "Friend"),
                                      clean_name(data.get("pet"), "Tiger"), skin)
        return JSONResponse({"user": user["id"], "secret": secret, "friend_code": user["friend_code"],
                             "name": user["name"], "pet": user["pet"]}, status_code=201)

    @app.websocket("/v1/ws")
    async def ws_endpoint(ws: WebSocket):
        # Browsers always send Origin; desktop clients do not. Refuse foreign web pages.
        origin = ws.headers.get("origin")
        if origin and origin not in cfg.allowed_origins:
            await ws.close(code=4403)
            return
        await ws.accept()
        await hub.serve(ws, client_ip(ws, cfg.trust_proxy))

    return app


def backup_database(db_path: str, dest: str) -> None:
    """Write a consistent copy of the database. Safe while the server is running."""
    db = Database(db_path)
    try:
        db.backup(dest)
    finally:
        db.close()


def restore_database(src: str, db_path: str, force: bool = False) -> str | None:
    """Replace the live database with a backup. Returns the path of the safety copy, if one was made.

    The backup is checked first (SQLite integrity and the tables TigerPet needs); the existing
    database is kept next to the new one with a timestamped ``.before-restore`` suffix.
    Stop the server before restoring.
    """
    import shutil
    import sqlite3
    import time
    from pathlib import Path

    src_path = Path(src)
    if not src_path.is_file():
        raise SystemExit(f"backup file not found: {src}")
    probe = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    try:
        if probe.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("the backup failed SQLite's integrity check; nothing was changed")
        tables = {r[0] for r in probe.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError:
        raise SystemExit("that file is not a TigerPet database (SQLite could not read it); nothing was changed") from None
    finally:
        probe.close()
    if not {"users", "friends"} <= tables:
        raise SystemExit("that file is not a TigerPet database; nothing was changed")
    target = Path(db_path)
    kept = None
    if target.exists():
        if not force:
            raise SystemExit(f"{db_path} already exists; stop the server and pass --force to replace it")
        kept = f"{db_path}.before-restore-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(target, kept)
    for suffix in ("-wal", "-shm"):
        stale = Path(str(target) + suffix)
        if stale.exists():
            stale.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_path, target)
    return kept


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="tigerpet_server", description="TigerPet multiplayer server")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--db")
    ap.add_argument("--ssl-keyfile")
    ap.add_argument("--ssl-certfile")
    sub = ap.add_subparsers(dest="command")
    bp = sub.add_parser("backup", help="copy the database to a file (safe while the server runs)")
    bp.add_argument("dest")
    rp = sub.add_parser("restore", help="replace the database with a backup (stop the server first)")
    rp.add_argument("src")
    rp.add_argument("--force", action="store_true", help="replace an existing database (a copy is kept)")
    args = ap.parse_args(argv)
    cfg = ServerConfig.from_env()
    cfg.host = args.host or cfg.host
    cfg.port = args.port or cfg.port
    cfg.db_path = args.db or cfg.db_path
    if args.command == "backup":
        backup_database(cfg.db_path, args.dest)
        print(f"backed up {cfg.db_path} to {args.dest}")
        return
    if args.command == "restore":
        kept = restore_database(args.src, cfg.db_path, args.force)
        print(f"restored {args.src} to {cfg.db_path}" + (f" (previous database kept as {kept})" if kept else ""))
        return
    import uvicorn

    public = cfg.host not in ("127.0.0.1", "localhost", "::1")
    if public and cfg.production and not (args.ssl_keyfile or cfg.trust_proxy):
        raise SystemExit("TIGERPET_PRODUCTION is set but the server would listen on a public address without TLS. "
                         "Put it behind an HTTPS/WSS reverse proxy and set TIGERPET_TRUST_PROXY=1, or pass "
                         "--ssl-keyfile/--ssl-certfile.")
    if public and not (args.ssl_keyfile or cfg.trust_proxy):
        print("WARNING: listening on a public address without TLS. Put the server behind an HTTPS/WSS "
              "reverse proxy (see docs/DEPLOYMENT.md) and set TIGERPET_TRUST_PROXY=1, or pass "
              "--ssl-keyfile/--ssl-certfile.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, ws_max_size=8192, ws_ping_interval=20,
                ws_ping_timeout=20, ssl_keyfile=args.ssl_keyfile, ssl_certfile=args.ssl_certfile,
                proxy_headers=False, server_header=False, log_level="info")


if __name__ == "__main__":
    main()
