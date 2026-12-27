"""Run the formal evaluation app behind a loopback-only mock identity gateway."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

import jwt
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from apps.evaluation.api import create_app
from apps.evaluation.database import initialize
from packages.evaluation.repository import Store
from packages.evaluation.schema_v2 import grants, projects

ISSUER = "https://local-gateway.example.invalid"
AUDIENCE = "aiedu-evaluation-local"
ROLES = ("student", "mentor", "reviewer", "admin")
MODES = (*ROLES, "unassigned", "anonymous")


def seed(url):
    engine = initialize(url)
    try:
        with engine.begin() as db:
            store = Store(db, "local-mentor")
            project = store.add(projects, dict(
                code="LOCAL-SSO", title="本机统一登录联调", team="虚构团队",
                members=[dict(subject="local-student", label="学生 A", lead=True, duty="联调")],
                representative="local-student",
            ))
            for role in ROLES:
                store.add(grants, dict(project_id=project, subject="local-" + role, role=role))
    finally:
        engine.dispose()


@contextmanager
def gateway(identity):
    """Use an isolated fixture database and an in-memory, ephemeral signing key."""
    with TemporaryDirectory(prefix="evaluation-local-sso-") as directory:
        folder = Path(directory)
        url = "sqlite:///" + (folder / "evaluation.db").as_posix()
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = folder / "issuer.pem"
        public.write_bytes(private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
        ))
        seed(url)
        with patch.dict(os.environ, EV_DATABASE_URL=url, EV_PUBLIC_KEY_FILE=str(public),
                        EV_ISSUER=ISSUER, EV_AUDIENCE=AUDIENCE, EV_MINIO_ENDPOINT="",
                        EV_PLATFORM_SQLITE="", EV_STUDENT_MAP_FILE=""):
            app = create_app(demo_mode=False, data_dir=folder)

            async def forward(scope, receive, send):
                if scope["type"] == "http" and scope["path"].startswith("/api/evaluation/"):
                    headers = [(name, value) for name, value in scope["headers"]
                               if name.lower() != b"authorization"]
                    if identity != "anonymous":
                        now = int(time.time())
                        token = jwt.encode(dict(iss=ISSUER, aud=AUDIENCE, sub="local-" + identity,
                                                iat=now, exp=now + 300), private, algorithm="RS256")
                        headers.append((b"authorization", ("Bearer " + token).encode("ascii")))
                    scope = {**scope, "headers": headers}
                await app(scope, receive, send)

            yield forward


def main():
    parser = argparse.ArgumentParser(description="本机统一登录联调，使用虚构项目与角色")
    parser.add_argument("--identity", choices=MODES, required=True)
    parser.add_argument("--port", type=int, default=8919)
    args = parser.parse_args()
    with gateway(args.identity) as app:
        uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
