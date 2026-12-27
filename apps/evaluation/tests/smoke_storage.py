"""验证从模拟对象存储交付到独立平台测试库回传的全流程。"""
import argparse
import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from minio import Minio
from PIL import Image
from sqlalchemy import update

from apps.evaluation.api import create_app
from apps.evaluation.database import initialize
from packages.core.db import Database
from packages.evaluation import rules
from packages.evaluation.repository import Store
from packages.evaluation.schema_v2 import grants, projects
from packages.evaluation.schema_v4 import outbox
from .bench_env import AUDIENCE, ISSUER, PG_BIN, database, db_version, identities

API = "/api/evaluation"
PROJECT = "LOCAL-T3"
ROLES = dict(mentor="mentor", student="student", admin="admin",
             alpha="reviewer", beta="reviewer", gamma="reviewer")
SERVER = """
from moto.server import ThreadedMotoServer
import sys
server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
server.start()
try:
    print(server.get_host_and_port()[1], flush=True)
    sys.stdin.buffer.read()
finally:
    server.stop()
"""


@contextmanager
def local_bucket(python):
    with subprocess.Popen([str(python), "-c", SERVER], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as child:
        try:
            port = int(child.stdout.readline())
            endpoint = f"127.0.0.1:{port}"
            user, password = secrets.token_hex(8), secrets.token_hex(18)
            s3 = Minio(endpoint, access_key=user, secret_key=password, secure=False)
            bucket = "isolated-evaluation"
            s3.make_bucket(bucket)
            with patch.dict(os.environ, EV_MINIO_ENDPOINT=endpoint, EV_MINIO_TLS="0",
                            EV_MINIO_USER=user, EV_MINIO_PASSWORD=password, EV_MINIO_BUCKET=bucket,
                            EV_MINIO_CA_FILE="", EV_MINIO_CREATE_BUCKET="0"):
                yield s3, bucket
        finally:
            child.stdin.close()
            child.wait(timeout=15)


def seed_evaluation(engine):
    with engine.begin() as db:
        store = Store(db, "mentor")
        project = store.add(projects, dict(code=PROJECT, source_code=PROJECT, title="本机联调",
            team="虚构项目组", members=[dict(subject="student", label="虚构学生", lead=True, duty="提交")],
            representative="student"))
        for subject, role in ROLES.items():
            store.add(grants, dict(project_id=project, subject=subject, role=role))
        due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        return rules.publish(store, project, "联调里程碑", "T3", due, "上传测试交付物")


def seed_platform(platform):
    platform.migrate(verbose=False)
    platform.execute("INSERT INTO project(id,code,name,ptype) VALUES(1,?,'测试项目','lab')", (PROJECT,))
    platform.execute("INSERT INTO student(id,sid,name) VALUES(1,'001','虚构学生')")
    platform.execute("INSERT INTO project_member(project_id,student_id) VALUES(1,1)")


def transfer(admin, fingerprint=None):
    command = [sys.executable, "-m", "apps.evaluation.platform_sync"]
    if fingerprint:
        command.extend(["--commit", fingerprint])
    result = subprocess.run(command, input=admin["Authorization"].removeprefix("Bearer "),
                            env=dict(os.environ, PYTHONIOENCODING="utf-8"), encoding="utf-8",
                            capture_output=True, timeout=30, check=True)
    return json.loads(result.stdout)


def verify_transfer(client, admin, version_key, mentor, engine, platform):
    response = client.post(API+"/results/"+version_key+"/allocations", headers=mentor, json=dict(
        confirmed=True, rule="本机联调", items=[dict(member_key="student", value=3.25)]))
    assert response.status_code == 200, response.status_code
    preview = client.get(API+"/signals/preflight", headers=admin)
    assert preview.status_code == 200 and preview.json()["data"]["eligible"] == 1
    assert platform.scalar("SELECT count(*) FROM project_signal") == 0
    expected_rows = [dict(signal_class="doc_delivery", metric="rubric_weighted_5", value=3.25)]
    query = "SELECT signal_class,metric,value FROM project_signal"
    assert transfer(admin, transfer(admin)["fingerprint"])["sent"] == 1
    assert platform.query(query) == expected_rows

    # 模拟平台已经入库、评价模块的回执未落盘。
    with engine.begin() as db:
        db.execute(update(outbox).values(status="pending", attempts=0, delivered_at=None, last_attempt=None))
    replay = transfer(admin)
    assert replay["replay"] == 1
    assert transfer(admin, replay["fingerprint"])["sent"] == 1
    assert platform.query(query) == expected_rows
    receipts = client.get(API+"/signals", headers=admin)
    assert [row["status"] for row in receipts.json()["data"]] == ["delivered"]
    assert transfer(admin)["batch"] == 0
    print("PASS: read-only preflight; one doc_delivery row; retry repaired receipt without a duplicate")


def verify(tmp, url, plan, platform, s3, bucket):
    headers = identities(tmp, [*ROLES, "third"])
    public = str(tmp/"public.pem")
    mapping = tmp/"students.json"
    mapping.write_text('{"student":"001"}', encoding="utf-8")
    with patch.dict(os.environ, EV_DATABASE_URL=url, EV_PUBLIC_KEY_FILE=public,
                    EV_ISSUER=ISSUER, EV_AUDIENCE=AUDIENCE, EV_PLATFORM_SQLITE=str(tmp/"platform.db"),
                    EV_STUDENT_MAP_FILE=str(mapping)):
        os.environ.pop("EV_DATABASE_URL_FILE", None)
        app = create_app(False, data_dir=tmp/"files")
        with TestClient(app) as client:
            verify_workflow(client, headers, plan, app.state.engine, platform, s3, bucket)


def verify_workflow(client, headers, plan, engine, platform, s3, bucket):
    assert client.get(API+"/ready").status_code == 200
    assert client.get(API+"/mode").json()["data"]["demo"] is False
    assert client.post(API+"/demo/mentor", json={}).status_code == 404
    mentor, student = headers["mentor"], headers["student"]
    path = API+"/milestones/"+plan
    data = dict(summary="模拟样本",checked="true",revision=0)
    image = io.BytesIO()
    Image.new("RGB",(100,80),"white").save(image, "PNG")
    content = image.getvalue()
    good = ("files", ("picture.png",content,"image/png"))
    bad = ("files", ("broken.pdf",b"%PDF-1.4","application/pdf"))
    result = client.post(path+"/versions", headers=student, data=data, files=[good,bad])
    assert result.status_code == 415, result.status_code
    assert not list(s3.list_objects(bucket))
    result = client.post(path+"/versions", headers=student, data=data, files=[good])
    assert result.status_code == 200, result.status_code
    version_key = result.json()["data"]["id"]
    version = API+"/versions/"+version_key
    assert len(list(s3.list_objects(bucket))) == 1
    assert client.get(version+"/files/0?role=mentor", headers=mentor).content == content
    assert client.get(version+"/files/0?role=student",headers=headers["third"]).status_code == 403
    copy = dict(position=0,page=1,masks=[[0,0,20,20]],confirmed=True)
    assert client.post(version+"/pages",headers=mentor,json=copy).status_code == 200
    assert client.post(path+"/decision",headers=mentor,json=dict(
        revision=1,confirmed=True,action="dispatch")).status_code == 200
    jobs = [(headers[who], j) for who in ("alpha","beta","gamma")
            for j in client.get(API+"/reviews/mine",headers=headers[who]).json()["data"]]
    assert len(jobs) == 2
    for reviewer, job in jobs:
        assert set(job) == {"id","summary","rubric","pages"}
        url = API+"/reviews/"+job["id"]
        assert client.get(version+"/files/0?role=mentor",headers=reviewer).status_code == 403
        response = client.get(url+"/pages/1",headers=reviewer)
        with Image.open(io.BytesIO(response.content)) as img:
            assert img.getpixel((10,10)) == (21,38,52)
        assert client.post(url+"/scores",headers=reviewer,json=[
            dict(mark=3,reason="模拟依据")]*5).status_code == 200
    assert client.post(path+"/decision",headers=mentor,json=dict(
        revision=1,confirmed=True,action="accept")).status_code == 200
    print("PASS: RS256, Moto S3 rollback, object permissions, masking, independent reviews, acceptance")
    verify_transfer(client, headers["admin"], version_key, mentor, engine, platform)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--moto-python",type=Path,required=True)
    cli.add_argument("--pg-bin",type=Path,default=PG_BIN)
    args=cli.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        with database(tmp,"postgresql",args.pg_bin) as url, local_bucket(args.moto_python) as storage:
            engine = initialize(url)
            try:
                plan = seed_evaluation(engine)
                print("PostgreSQL", db_version(engine))
            finally:
                engine.dispose()
            with closing(Database("sqlite:///"+(tmp/"platform.db").as_posix())) as platform:
                seed_platform(platform)
                verify(tmp, url, plan, platform, *storage)
