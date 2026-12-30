#!/usr/bin/env bash
# Build the standalone evaluation stack for the defense machine from the checked-out source.
set -euo pipefail

package="$RUNNER_TEMP/evaluation-defense-package"
mkdir -p "$package"
export EV_DB_PASSWORD="$(openssl rand -hex 24)"
export EV_OBJECT_PASSWORD="$(openssl rand -hex 24)"
compose=(docker compose -f apps/evaluation/compose.yaml)
images=(postgres:16-alpine aiedu-evaluation-demo-objects aiedu-evaluation-demo-evaluation)

test "$(uname -m)" = x86_64
"${compose[@]}" config --quiet
"${compose[@]}" pull postgres
"${compose[@]}" build objects evaluation

python3 - <<'PY'
import os
import re
from pathlib import Path

package = Path(os.environ["RUNNER_TEMP"]) / "evaluation-defense-package"
source = Path("apps/evaluation/compose.yaml").read_text(encoding="utf-8")
image_names = {
    "objects": "aiedu-evaluation-demo-objects",
    "evaluation": "aiedu-evaluation-demo-evaluation",
}
block = r"(?m)^  (objects|evaluation):\n((?:    (?!build:).*\n)*?)    build:\n      context: [^\n]+\n      dockerfile: [^\n]+\n"
runtime, replacements = re.subn(
    block,
    lambda m: f"  {m[1]}:\n{m[2]}    image: {image_names[m[1]]}\n",
    source,
)
if replacements != len(image_names):
    raise SystemExit("Compose build services have changed. Recheck the offline image mapping.")
(package / "compose.yaml").write_text(runtime, encoding="utf-8")
PY
docker compose -f "$package/compose.yaml" config --quiet
diff -u <(printf '%s\n' "${images[@]}" | sort) \
    <(docker compose -f "$package/compose.yaml" config --images | sort)
{
    printf 'Source: %s\n' "$(git rev-parse 5d8bcec28fc3c85007e657595e49748c21cb7159)"
    printf 'Workflow: %s\n' "$(git rev-parse HEAD)"
    printf 'Build run: %s/%s/actions/runs/%s\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$GITHUB_RUN_ID"
    printf 'Build time (UTC): %s\n' "$(date -u +%FT%TZ)"
    docker version --format 'Docker {{.Server.Version}}'
    docker compose version
    for image in "${images[@]}"; do
        docker image inspect --format '{{index .RepoTags 0}} {{.Id}} {{.Os}}/{{.Architecture}}' "$image"
        test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64
    done
} | tee "$package/BUILD.txt"
for image in "${images[@]}"; do
    docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' "$image" | sed "s|^|$image |"
done > "$package/IMAGE-IDS.txt"
docker image save "${images[@]}" | gzip -1 > "$package/evaluation-demo-images.tar.gz"

cat > "$package/README.md" <<'EOF'
# AI_EDU-03 答辩离线演示

此包包含 Linux amd64 的 PostgreSQL 16、MinIO 与 AI_EDU 评价模块镜像，以及独立的 Compose 配置。目标主机需要 Docker Engine 与 Docker Compose v2。使用 Docker Desktop 的 Windows 主机请选择 Linux 容器模式。

解压 ZIP 后进入含有 compose.yaml 的目录。在该目录新建 UTF-8 文件 .env，每行写一个变量。分别为 EV_DB_PASSWORD 与 EV_OBJECT_PASSWORD 生成不同的随机长字母数字串，至少 24 个字符。演示库使用本机数据卷和虚构账号。

```text
EV_DB_PASSWORD=填入生成的数据库密码
EV_OBJECT_PASSWORD=填入另一个随机密码
```

在 PowerShell 中也可以直接生成 .env。

```powershell
@(
  "EV_DB_PASSWORD=$([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))"
  "EV_OBJECT_PASSWORD=$([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))"
) | Set-Content -Encoding ascii .env
```

```sh
docker image load -i evaluation-demo-images.tar.gz
docker compose up -d --no-build --pull never --wait --wait-timeout 180
docker compose ps
curl http://127.0.0.1:8916/api/evaluation/ready
```

在本机浏览器打开 http://127.0.0.1:8916/evaluation/。就绪接口应返回 {"ready":true}。演示完用 docker compose down 停止服务，保留演示数据卷。

Linux 或带有 sha256sum 的环境可以用 sha256sum -c SHA256SUMS.txt 核对文件。Windows PowerShell 可用 Get-FileHash .\evaluation-demo-images.tar.gz -Algorithm SHA256，与 SHA256SUMS.txt 中相应行比对。BUILD.txt 记录源码提交、镜像版本及构建环境。
EOF

cd "$package"
sha256sum evaluation-demo-images.tar.gz compose.yaml IMAGE-IDS.txt BUILD.txt README.md > SHA256SUMS.txt
cat SHA256SUMS.txt
du -h evaluation-demo-images.tar.gz
