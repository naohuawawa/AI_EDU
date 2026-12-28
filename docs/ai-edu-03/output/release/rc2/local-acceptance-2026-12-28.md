# AI_EDU-03 本机验收记录 · 2026-12-28

本轮使用 Windows 本机、Python 3.14.2、临时 SQLite、临时 PostgreSQL 16.16、模拟网关及虚构角色。对象存储冒烟测试由 MinIO Python 客户端连接本机 Moto S3。三份 Compose 文件通过 Compose Specification YAML 结构校验。本机无 Docker 引擎，容器启动和真实 MinIO TLS 联调待运行。校内验收状态见 [CA-01 至 CA-12](../campus-acceptance.csv)。

Python 模块回归 51 项测试通过，含 102 个通过的子测试。前端 7 项测试通过。

后续已在独立 Linux Docker 运行器完成演示 Compose 启动和真实 MinIO TLS 测试，环境及证据见 [容器与 TLS 实测记录](compose-validation-2026-12-28.md)。

| 编号 | 本机结果 | 执行证据 |
| --- | --- | --- |
| CA-01 | 通过 | 通过模拟网关访问工作台、就绪和角色接口。学生、导师、评审、管理员分别取得项目授权，匿名请求返回 401，未授权身份取得空角色。正式模式的演示登录及演示回传接口返回 404。 |
| CA-02 | 通过 | `test_authorized_task_catalog_and_publish` 验证来源任务范围、有效 T3 发布以及越项目请求拒绝。 |
| CA-03 | 通过 | `test_source_task_rubric_members_and_snapshots`、`test_team_membership_changes` 和上传冒烟测试验证本人贡献、提交人限制、匿名摘要、版本快照和附件访问范围。 |
| CA-04 | 通过 | `test_page_metadata_mask_and_assignment_permissions` 及 PostgreSQL + Moto S3 冒烟测试验证两位评审获取匿名副本及量规，原件和他人的当前任务受权限保护。 |
| CA-05 | 通过 | `test_equal_threshold_and_locked_version` 验证分差等于阈值时直接进入待验收且无追加评审。 `test_extra_review_and_return` 验证超过阈值只追加一名评审，其评分提交后进入待验收。 |
| CA-06 | 通过 | `test_page_metadata_mask_and_assignment_permissions` 验证身份线索举报使当前轮失效，旧轮评分返回 409，新版补交后仍可查询旧轮退回记录。 |
| CA-07 | 通过 | `test_allocation_is_explicit_private_and_idempotent` 和 `test_individual_feedback_boundaries` 验证个人成绩重复确认、本人结果和反馈可见范围。 |
| CA-08 | 通过 | `test_preflight_is_read_only_and_scoped`、`test_signed_transfer_and_project_scope` 和 `test_postgres_source_and_secret_file` 验证工作台只读、独立 CLI 正式回传与成功回执。 |
| CA-09 | 通过 | `test_reconciliation_after_lost_ack` 模拟平台已写但回执丢失。错误映射引起冲突；修正映射后识别 1 条重放记录、补齐回执、目标库仍为 1 行，下轮预检待回传 0 条。 |
| CA-10 | 部分覆盖 | 本机验证令牌有效期、越权、请求大小和附件类型检查，以及评分审计与失败回滚；校内网关登录日志及跨系统审计对账待现场确认。 |
| CA-11 | 汇总 P95 达标，首轮超标 | 两次各 100 人、20 轮、6,400 个请求，均为 0 错误。任务列表首轮两次均超过 500 ms。分项结果见下表。 |
| CA-12 | 本机恢复通过 | 临时 SQLite 备份恢复到独立路径，核对原件字节、版本标识、个人成绩和成功回执。独立恢复进程的就绪检查及损坏备份拒绝均通过。正式 PostgreSQL 与 MinIO 恢复待联调。 |

## CA-11 两次压测

两次均从新建的临时 PostgreSQL 库、独立 API 进程启动，以 100 个签名身份依次并发请求任务列表、匿名件预览和评分。20 轮主路径共 6,000 请求，追加评审相关 400 请求。评分与审计均为 2,200 条，追加评审 200 条。数据库核对未发现重复或遗漏。汇总与逐轮 P95 按各接口请求分别计算。

| 指标 | 首次 | 独立复测 |
| --- | ---: | ---: |
| 执行时间（UTC+8） | 00:55:26 | 00:59:03 |
| 任务列表汇总 P95（ms） | 441.2 | 425.1 |
| 匿名件预览汇总 P95（ms） | 320.3 | 299.8 |
| 评分汇总 P95（ms） | 470.6 | 468.0 |
| 任务列表首轮 P95（ms） | 751.4 | 796.9 |
| 第 2 至 20 轮各接口最高 P95（ms） | 493.0 | 495.7 |
| 请求错误数 | 0 / 6,400 | 0 / 6,400 |

两次原始记录均通过 `verify_benchmark` 的请求唯一性、摘要校验和分位数复算。CSV 保存在本机 `apps/evaluation/var/teacher-acceptance-pg-20261228*/`。保留首轮样本，校内验收同时记录首轮与汇总结果。

后续分段计时、两组预热对照与历史原始输出见 [CA-11 首轮延迟复测](cold-start-2026-12-28.md)。

- 首次 CSV SHA-256 `d45b98562877ff43f3463e3cd25996262b9ee61e08f947fa33708614c245860e`
- 复测 CSV SHA-256 `80417f3db3e9616fcbd4fd2b1a98b4b7c37e566a3cb055d90f8feeba590e418c`

## CA-12 恢复计时

本机测试从准备可核验样本到完成附件、成绩和回执对账用时 1.51 秒。独立临时服务启动与就绪检查覆盖在另外一条 0.80 秒的命令行恢复用例中。这两条均为测试夹具端到端用时，校内容量及数据量下的恢复时间待测。

## 复现

```text
python -m pytest -q --durations=0 apps/evaluation/tests
npm --prefix apps/evaluation/web run test
python -m apps.evaluation.tests.smoke_storage --moto-python <Moto环境Python> --pg-bin <PostgreSQL工具目录>
python -m apps.evaluation.tests.benchmark --backend postgresql --rounds 20 --pg-bin <PostgreSQL工具目录> --output <新证据目录>
python -m apps.evaluation.tests.verify_benchmark <证据目录>
```

`test_postgres_source_and_secret_file` 需要在 `apps/evaluation/var/benchmark/node_modules/@embedded-postgres/windows-x64/native/bin` 提供测试组件。
