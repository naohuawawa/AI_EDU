# AI_EDU-03 本机三项联调记录 · 2026-12-28

项目为教学智能体项目制学习评价模块。测试环境为 Windows 本机，评价库使用临时 PostgreSQL 16.16，主平台接收端使用独立 SQLite 测试库，附件使用 MinIO Python 客户端连接本机 Moto S3，网关使用一次性 RSA 密钥。全部账号、项目、附件和成绩均为虚构数据。联调脚本提交为 `c253ef753cb5d6a36604933353bc9ee143dd70de`。

| 联调项 | 结果 | 实测记录 |
| --- | --- | --- |
| 模拟统一登录 | 通过 | 模拟网关签发并注入 RS256 JWT。学生、导师、评审、管理员由模块项目授权表取得各自角色。匿名返回 401，未授权身份角色为空。另核对过期、错误签发方及错误受众。登录相关 3 项测试通过，含 4 个角色子测试。 |
| 附件上传与读取 | 通过 | 学生上传 PNG 后桶内 1 个对象。授权导师读取的字节与提交一致，未授权学生及评审访问原件时返回 403，分配到任务的评审能读取遮挡后的副本。损坏 PDF 返回 415，部分上传回滚后桶内 0 个对象。 |
| 成绩回传 | 通过 | 对同一次附件交付完成双评、导师验收与个人确认。Web 预检返回 1 条可回传记录，仍为只读。平台 CLI 提交后测试库生成 1 条 `doc_delivery` 信号。模拟回执丢失并重试后，信号仍为 1 条，回执为 `delivered`，待回传数为 0。回传专项 5 项测试通过。 |

校内真实网关、MinIO TLS 和主平台接收端仍需用校内账号及部署环境复测。上一轮百人压测的首轮任务列表超标记录见 [本机验收报告](local-acceptance-2026-12-28.md)。

## 复现

先准备 [统一登录说明](../../../../../apps/evaluation/GATEWAY.md) 中的前端构建产物和 Python 依赖，再在仓库根目录执行。全流程场景需本地 PostgreSQL 工具和独立的 Moto server Python 环境。

```text
python -m pytest -q apps/evaluation/tests/test_local_gateway.py apps/evaluation/tests/test_release.py -k "local_gateway or release_authentication"
python -m apps.evaluation.tests.smoke_storage --moto-python <Moto环境Python> --pg-bin <PostgreSQL工具目录>
python -m pytest -q apps/evaluation/tests/test_platform_sync.py -k "signed_transfer or postgres_source or mapping_and_membership or preflight_is_read_only or reconciliation_after_lost_ack"
```

仓库附有 [脱敏关键日志](local-integration-2026-12-28-log.txt)。原始输出保存在本机 `apps/evaluation/var/local-integration-20261228/`，其中 `04-end-to-end.log` 记录同一交付贯通至信号与回执。
