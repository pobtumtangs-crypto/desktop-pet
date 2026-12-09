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
            given = str(data.get("key", ""))
            if not hmac.compare_digest(given.encode(), cfg.registration_key.encode()):
                hub.auth_fail.hit(ip)
                raise HTTPException(403, "this server needs an invitation key")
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


def main() -> None:
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(description="TigerPet multiplayer server")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--db")
    ap.add_argument("--ssl-keyfile")
    ap.add_argument("--ssl-certfile")
    args = ap.parse_args()
    cfg = ServerConfig.from_env()
    cfg.host = args.host or cfg.host
    cfg.port = args.port or cfg.port
    cfg.db_path = args.db or cfg.db_path
    public = cfg.host not in ("127.0.0.1", "localhost", "::1")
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
