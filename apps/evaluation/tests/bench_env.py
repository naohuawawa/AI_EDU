"""压测专用的本机临时数据库、签名身份和独立 ASGI 进程。"""
import os
import secrets
import socket
import subprocess
import time
from contextlib import ExitStack, contextmanager
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import text

from .bench_timing import measured, observe_database, profile_first_wave

LOCAL = "127.0.0.1"
ISSUER = "isolated-benchmark"
AUDIENCE = "evaluation-benchmark"
PG_BIN = (Path(__file__).resolve().parents[1] / "var/benchmark/node_modules"
          / "@embedded-postgres/windows-x64/native/bin")


@contextmanager
def database(tmp, backend, pg_bin=PG_BIN):
    """不读环境中的业务库地址。只在新建的空临时目录内建库。"""
    if backend == "sqlite":
        yield "sqlite:///" + (tmp / "bench.db").as_posix()
        return
    password = secrets.token_hex(24)
    pwfile = tmp / "init.password"
    pwfile.write_text(password + "\n", encoding="ascii")
    data = tmp / "cluster"
    with socket.socket() as sock:
        sock.bind((LOCAL, 0))
        port = sock.getsockname()[1]
    args = ["-D", str(data)]
    subprocess.run([str(pg_bin / "initdb"), *args, "-U", "evbench", "-A", "scram-sha-256",
                    "--pwfile", str(pwfile), "--encoding=UTF8", "--locale=C"],
                   stdout=subprocess.DEVNULL, check=True)
    pwfile.unlink()
    ctl = [str(pg_bin / "pg_ctl"), *args, "-w", "-t", "40"]
    logfile = tmp / "postgres.log"
    try:
        subprocess.run([*ctl, "-l", str(logfile), "-o", f"-h {LOCAL} -p {port}", "start"],
                       stdout=subprocess.DEVNULL, check=True)
        yield f"postgresql+psycopg://evbench:{password}@{LOCAL}:{port}/postgres"
    finally:
        if (data / "postmaster.pid").exists():
            subprocess.run([*ctl, "-m", "fast", "stop"], stdout=subprocess.DEVNULL, check=True)


def identities(tmp, reviewers):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (tmp / "public.pem").write_bytes(private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    now = int(time.time())
    return {user: {"Authorization": "Bearer " + jwt.encode(
        dict(sub=user, aud=AUDIENCE, iss=ISSUER, iat=now, exp=now+1800),
        private, algorithm="RS256")} for user in reviewers}


def serve(tmp, url, ready, done, profile, prewarm):
    import uvicorn
    from sqlalchemy.engine import Engine
    from apps.evaluation.api import create_app
    from apps.evaluation.identity import Identity
    from packages.evaluation.repository import Store

    os.environ.update(EV_DATABASE_URL=url, EV_PUBLIC_KEY_FILE=str(tmp / "public.pem"),
                      EV_ISSUER=ISSUER, EV_AUDIENCE=AUDIENCE, EV_MINIO_ENDPOINT="",
                      EV_PREWARM_REVIEW_POOL="1" if prewarm else "0")
    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            start = time.perf_counter()
            await super().startup(sockets)
            if self.started:
                if profile:
                    observe_database(app.state.engine)
                port = self.servers[0].sockets[0].getsockname()[1]
                ready.send((port, round((time.perf_counter()-start)*1000, 2)))

        async def on_tick(self, counter):
            return done.is_set() or await super().on_tick(counter)

    with ExitStack() as patches:
        if profile:
            patches.enter_context(patch.object(Identity, "subject", measured("auth")(Identity.subject)))
            patches.enter_context(patch.object(Engine, "connect", measured("acquire")(Engine.connect)))
            patches.enter_context(patch.object(Store, "assigned", measured("repository")(Store.assigned)))
        app = create_app(demo_mode=False, data_dir=tmp / "store")
        target = profile_first_wave(app) if profile else app
        LocalServer(uvicorn.Config(target, host=LOCAL, port=0, access_log=False,
                                   proxy_headers=False, log_level="warning")).run()


@contextmanager
def server(tmp, url, profile=False, prewarm=False):
    context = get_context("spawn")
    ready, send = context.Pipe(duplex=False)
    done = context.Event()
    child = context.Process(target=serve, args=(tmp, url, send, done, profile, prewarm))
    child.start()
    send.close()
    try:
        if not ready.poll(45):
            raise TimeoutError("API 启动超时")
        port, startup_ms = ready.recv()
        yield f"http://{LOCAL}:{port}/api/evaluation/reviews", startup_ms
    finally:
        ready.close()
        done.set()
        child.join()
        if child.exitcode:
            raise RuntimeError("独立评审服务异常退出")


def db_version(engine):
    pg = engine.dialect.name == "postgresql"
    with engine.connect() as db:
        return db.scalar(text("SHOW server_version" if pg else "SELECT sqlite_version()"))
