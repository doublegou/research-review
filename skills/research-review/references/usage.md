# 工具与项目入口

这五个 Skills 必须作为一个完整包使用，共享同版本 Python 工具。插件位置与研究数据位置分开。

找到本 Skill 所属插件根目录，不要假设当前目录是插件目录。所有命令通过以下入口调用（路径替换成实际绝对路径）：

```text
python3 <plugin-root>/skills/research-review/scripts/run.py doctor
python3 <plugin-root>/skills/research-review/scripts/run.py validate --project <research-project>
python3 <plugin-root>/skills/research-review/scripts/run.py next --project <research-project>
python3 <plugin-root>/skills/research-review/scripts/run.py phase-context --project <research-project> --phase <current>
```

工具未安装时，在有安装授权后执行 `python3 <plugin-root>/skills/research-review/scripts/bootstrap.py`。这只准备隔离环境，不创建科研审批或联网检索。无需为 Python 包配置模型 Key，推理由当前 Codex 提供。

首次研究用 `init --question <真实研究问题> --domain <领域> --output <独立空目录>`。命令结构、阶段字段用 `--help`、对应 schema 和 phase-context 返回的 procedure 获取，不重新实现已有工具。

先读取 research/protocol/PROTOCOL.json、README.md、research/DECISIONS.md。正式记录在 .review，README.md 是导航，不能作为批准凭据。工具只能验证结构与来源关联，不能证明解释正确。

非零返回时检查错误，不立即开始新的 run 或扩大预算。收到 RECOVERY_REQUIRED 先保存意外的手工编辑，再按对应 recover 命令处理。lab 仅用于虚构工程验证，不能用其结果冒充正式审核。

开始前检查 --help 和当前阶段。阶段状态只通过 advance 更新；方案、筛选、证据、综合和写作的人工审核遵循原生专用命令。不要为绕过阻塞更改状态文件。
