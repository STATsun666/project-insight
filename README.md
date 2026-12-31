# Project Insight

**用一份持续修订的报告，留住项目里仍然成立的结论。** 打开报告，能找到当前判断、决策依据、复做方法和失效条件。试验流水仍留在原来的工作记录里。

0.4 · [技能入口](skills/project-insight/SKILL.md) · [更新前](examples/pilot/INSIGHT.md) · [更新后](examples/reviewed/INSIGHT.md) · [MIT](LICENSE)

## 直接试用

```text
$project-insight 我有一段时间没看这个项目了。结合最近的决定，
哪些结论还能用？哪些地方需要重新核实？本轮只读。
```

要写回时可以说「把核实后的结论更新到原报告，保留手写内容」。默认沿用项目指定的长期手册，否则使用项目根的 `INSIGHT.md`。首次整理时回查早期仍有效的成果。没有实质变化就保留原稿。

## 安装

复制整个 [skills/project-insight](skills/project-insight/) 到目标项目的 `.agents/skills/`，或个人 `~/.codex/skills/`。设置了 `CODEX_HOME` 时使用其下的 `skills/`。升级前比对并备份已有同名目录。

确认目录结构形如 `.agents/skills/project-insight/SKILL.md`。从目标项目根开启新会话，用 `$project-insight` 点名。该技能可独立使用，支持普通 Markdown，也可接收 `persistent-goal` 的工作草稿。

想让执行者长久维护报告，可把这段合入目标项目已有的 `AGENTS.md`，并保留其他规则。

> 接手先读 INSIGHT.md 的摘要和相关主题，再查本轮更正与原件。执行任务时，若重要结论、做法或适用范围有实质变化，用 project-insight 原位更新。保留手写内容。仅查阅、审计、拟目标或没有新认识时不写。

规则只在宿主加载并执行相关指令时生效。关闭会话后没有后台监听进程。

## 看看为什么原件没变也要查新

[虚构的导览卡试点](examples/pilot/)最初建议两个展厅都换版。原统计表没有改动，[新决定](examples/pilot/evidence/decision.md)要求剔除员工并逐厅核批。东厅访客完成率虽有 82.5%，仍在等批准。西厅恰好达到 80% 并已获批。参见[复核后的报告](examples/reviewed/INSIGHT.md)。

从仓库根运行下面的只读示例。需要 Python 3.8+，仅使用标准库。日常手写报告不要求安装 Python。

```sh
python -B -X utf8 skills/project-insight/scripts/insight.py --root examples/pilot inspect --brief
python -B -X utf8 skills/project-insight/scripts/insight.py --root examples/pilot handoff notes.md --brief --scope evidence
python -B -X utf8 skills/project-insight/scripts/insight.py --root examples/pilot locate
```

- 查看 `counts` 与 `items`。输出有 `next_cursor` 时，可在相同查询加 `--cursor` 继续。普通链接、未登记材料和未读范围都要另核。
- `locate` 帮助找回分散的约束。别称和委婉限制可能漏掉。操作前核对原始决定和授权。
- 仅在获准更新时用 `patch` 按原版本修改唯一匹配的旧段。完整提交 `apply` 必须传入整份新稿。详见[本地工具](skills/project-insight/references/local-tools.md)及[交接说明](skills/project-insight/references/handoff.md)。

## 开发与测试

运行 `python -B -X utf8 -m unittest discover -s tests -v`。测试在临时项目完成。反馈问题时请使用脱敏或虚构样例，并说明操作系统、Python 版本、预期和实际结果。

## English quick start

Project Insight maintains a single Markdown report of decisions, evidence, repeatable methods and limits. Copy [skills/project-insight](skills/project-insight/) into your project's `.agents/skills/` or your personal Codex skills directory, then start a new session.

```text
$project-insight Review the latest source files and approvals.
Update the existing report where conclusions changed and preserve my handwritten notes.
```

Ask for a read-only review to leave files untouched. Optional Python 3.8+ tools support paginated reading, evidence checks and revision-checked edits. File fingerprints cannot detect decisions that were never recorded. The skill does not monitor your project in the background.
