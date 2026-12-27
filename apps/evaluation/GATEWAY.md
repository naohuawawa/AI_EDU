# 统一登录网关联调

## 网关与模块约定

- 网关在同一站点转发 `/evaluation/` 和 `/api/evaluation/`，保留原路径。用户完成上游登录后，网关在转发 API 请求时清除浏览器提交的 `Authorization`，写入 `Authorization: Bearer <JWT>`。前端按同源请求访问，不需要读取或保存 JWT。
- 签发方使用 `RS256` 和至少 2048 位的 RSA 密钥。私钥由签发方管理；模块通过 `EV_PUBLIC_KEY_FILE` 读取配对的 PEM 公钥。校内容器将该公钥挂载到 `/run/secrets/issuer_public`。更换签发密钥时，协调网关签发与模块公钥更新并重新启动模块。
- `iss` 必须与 `EV_ISSUER` 对应，`aud` 必须包含 `EV_AUDIENCE`。`sub` 是稳定、区分大小写的账号标识，要求为 1–96 个可打印字符且两端无空白。`iat`、`exp` 使用 Unix 秒，令牌要在有效期内且签发时间不能在未来。
- 为账号授予角色时，将同一个 `sub` 写入相应项目的 `ev_role_grant.subject`。模块按项目授权查询角色。合法的 JWT 可以建立身份，未授权账号查询 `/api/evaluation/session` 得到空角色列表。
- 就绪检查 `GET /api/evaluation/ready` 返回 `200` 及 `{"ready":true}` 后，用测试账号调用 `GET /api/evaluation/session`，核对 `200` 与预期角色。受保护接口收到缺失、过期或签发方、受众不匹配的令牌时返回 `401`。

## 本机模拟签发与转发

在仓库根目录安装 `apps/evaluation/requirements.txt` 的 Python 依赖并构建工作台。下列命令可以在已激活的虚拟环境中执行。

```text
npm --prefix apps/evaluation/web ci --ignore-scripts
npm --prefix apps/evaluation/web run build
python -m apps.evaluation.tests.local_gateway --identity mentor
```

模块监听 `127.0.0.1:8919`。在本机打开 [工作台](http://127.0.0.1:8919/evaluation/)、[模式](http://127.0.0.1:8919/api/evaluation/mode) 和 [会话角色](http://127.0.0.1:8919/api/evaluation/session)。预期模式为 `demo: false`，会话返回 `mentor`。切换账号时停止当前进程，再用 `--identity student`、`reviewer`、`admin`、`unassigned` 或 `anonymous` 重启。后两项分别验证空授权和 `401`。用 `Ctrl+C` 结束。

模拟器在同一进程生成一次性 RSA 密钥并在转发时签发 5 分钟令牌，正式模式模块执行实际验签。项目、账号授权和附件目录均为临时本机数据。模拟器固定使用回环监听，用于验证身份注入、验签和授权约定。校内对接时使用实际网关、测试账号与签发公钥重新执行上述检查。
