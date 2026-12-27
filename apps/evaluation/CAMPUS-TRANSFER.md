# 平台成绩回传联调清单

联调使用主平台测试库、独立评价库、虚构学生和获授权的测试管理员。先在副本完成 CA-08 和 CA-09，再由主平台负责人安排校内测试。

- [ ] **目标库迁移。** 主平台 SQLite 已通过平台迁移入口应用 `migrations/007_signal_dedupe.sql`。使用 `PRAGMA index_list('project_signal');` 确认有唯一索引 `idx_signal_identity`，使用 `PRAGMA index_info('idx_signal_identity');` 核对列依次为 `project_id`、`student_id`、`signal_class`、`metric`、`raw_ref`、`occurred_at`。
- [ ] **学生映射。** `EV_STUDENT_MAP_FILE` 写入 JSON 对象，键为网关 JWT 的学生 `sub`，值为主平台 `student.sid`。键和值均为唯一字符串，学号保留前导零，例如 `{"example-student":"001"}`。Web 侧只读挂载。
- [ ] **平台项目成员。** 待回传项的来源项目编码与平台 `project.code` 一致，映射后的学号存在于 `student.sid`，并由 `project_member` 关联至该项目。测试管理员持有对应评价项目的 `admin` 授权，成绩已经过个人确认并进入回传队列。
- [ ] **分离数据源和写入端。** 回传 CLI 的 `EV_DATABASE_URL` 或 `EV_DATABASE_URL_FILE` 指向独立的正式模式评价测试库，两者任选其一。工作台的 `EV_PLATFORM_SQLITE` 指向一致的只读平台快照；需要实际写入时，由平台侧独立 CLI 将该变量指向目标测试库，工作台容器继续使用只读副本。
- [ ] **只读预检。** 在工作台检查待回传和重试统计。随后平台侧执行 `python -m apps.evaluation.platform_sync`，在提示中输入签发给测试管理员的短期 JWT。核对批次数量、`eligible`、`unmapped`、`not_member`、`conflict`、`replay` 与预检指纹。处理差异后重新预检。
- [ ] **提交及重试对账。** 对接负责人确认后，执行 `python -m apps.evaluation.platform_sync --commit <最新预检指纹>`。按固定来源核对平台测试库中的交付信号行和评价库成功回执。在隔离副本模拟平台写入成功、评价回执尚未更新，再重新预检和提交。核对同一来源仍为一行、评价回执已补齐，保留脱敏结果。

预检指纹绑定数据库路径、当前批次与重放状态。回传发生中断或业务数据变化后，重新生成当前批次指纹。验收记录保留总数、结果、环境和时间，凭据、JWT 与学生映射留在受控环境。
