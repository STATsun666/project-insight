# 按需查阅与写入

把 `TOOL` 换成技能目录下的 `scripts/insight.py`，`ROOT` 换成项目根。使用 Python 3.8+ 标准库。默认报告为 `ROOT/INSIGHT.md`，自定义报告在子命令前加 `--report "资料/手册.md"`。输出 UTF-8 JSON。失败时非零退出，错误写入标准错误。只读指令不会创建缺失报告。

## 少读一点，保留查回去的路

```text
python -B -X utf8 "TOOL" --root "ROOT" inspect --brief
python -B -X utf8 "TOOL" --root "ROOT" inspect --brief --topic 排班
python -B -X utf8 "TOOL" --root "ROOT" inspect --brief --section 17
python -B -X utf8 "TOOL" --root "ROOT" locate
```

- 首条给开头预览和引用问题。预览正文最多 1,200 字符。要完整开头用 `--section 0`。按标题片段搜主题，再用返回的标题行号替换 17 读取该节和子节。行号只对本版有效。主题未命中要换词或直接搜全文。
- `--brief` 控制每页 JSON 的字符数。默认 2,400，可用 `--limit 1200` 至 `12000`。这不是模型 token 或硬性阅读上限。先查 `counts`，再看 `items`。有 `next_cursor` 表示仍有内容，原命令加 `--cursor "返回的值"` 继续。必要的告警或材料未读完时别下结论。游标失效从头查。超长正文逐页拼接 `text`。单条记录过长时按 `offset` 拼接 `fragment` 至 `more` 为假，再解析 JSON。去掉精简参数直接用 `inspect` 返回完整标题及问题列表。
- `locate` 在报告中按关键词找限制、更正和用量，带回行号、上级标题与相同编号的条文。加 `--book "工作草稿/选型.md"` 改查该草稿。线索默认最多 1,200 字符，可用 `--limit` 调整。委婉限制、别称、同号异章和超长条款可能遗漏或错配。回到原始规则、实际流水和后续签发文件核实。草稿登记的来源对照见[交接说明](handoff.md)。

## 哪些证据要回查

`revision` 是报告原始字节的 SHA-256，未建档时为 `absent`。工具检查常见单行 Markdown 相对链接，支持百分号编码和尖括号包住的空格路径。跳过常见围栏示例、行内代码、网页和纯锚点。没有检查完整 Markdown 语法、锚点、网页或内容真伪。

`plain_link` 列出无指纹链接，需人工回看。遇到 `changed` 核对修订的实际内容，`missing` 查路径迁移，`outside` 和 `unreadable` 明确自动比对的缺口。新文件仍须另查。

只对容易原地改写的关键原件登记指纹。运行 `python -B -X utf8 "TOOL" --root "ROOT" fingerprint "数据/结果.csv"`，参数相对**报告所在目录**，可用项目内 `../`。核实原件后把返回的 `marker` 紧接在它支持的相对链接后。原件修订后先复核，再决定是否更新。不要只为消除告警刷新指纹。

## 局部修改与完整提交

已获授权且确有实质更新时，先读取要改的原段及对应的 `revision`。只改几处时，用 UTF-8 JSON 表示每对原文和新文，单项也可只传一个对象。

```json
[
  {"old":"建议两区切换。","new":"仅甲区可切换。"},
  {"old":"乙区等待排期。","new":"乙区未获批，沿用原流程。"}
]
```

```text
python -B -X utf8 "TOOL" --root "ROOT" patch --base "读到的版本" --edits "改动.json"
python -B -X utf8 "TOOL" --root "ROOT" apply --base "读到的版本" --draft "完整新稿.md"
```

- `patch` 只改已有报告。所有旧段均需在同一原稿中唯一匹配，彼此不重叠。原段重复时多给一点上下文。任一项失败整批不写。保留其他字节，包括手记和换行。提交后检查首屏、相关节和引用。
- 首次建档用 `apply --base absent`。已有整份新稿时可用 `apply`。**传入片段会替换整份报告。** 无临时文件写权限时省略 `--edits` 或 `--draft`，用 Python 子进程的 `input=text.encode('utf-8')` 传入字节。避免旧 PowerShell 文本管道破坏中文。
- `conflict` 要重读合并，不能拿新版本号强推旧稿。`busy` 表示有人写入或锁文件遗留，不要擅自删锁。无变化返回 `unchanged`。
- 同一协议的本地写者用独占锁、版本核对和原子替换，新文件通过硬链接创建。父目录须存在。外部编辑器在最后检查后仍可改动，不能保证跨设备同步、完整权限元数据或多文件一致性。
