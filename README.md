# AI 合同审查协作平台（contract-review-platform）

> **个人项目声明**：作者为 2026 届应届生，本项目为个人学习/求职作品。仓库内示例合同（公司、金额、条款）全部为虚构并明确标注，故意埋入风险点用于演示与评测；无真实业务数据、无生产用户。审查结果为规则 + LLM 的辅助提示，**不构成法律意见**。

面向 AI 全栈工程师岗位的全栈项目：上传合同 → 条款切分 → 规则引擎 + LLM 双路风险标注（证据高亮）→ 条款级批注协作 → 版本 diff → 审查报告导出。**零依赖可运行**：后端仅用 Python 标准库，前端原生 HTML/CSS/JS，无构建步骤；无 API Key 时自动使用离线 mock，完整流程照常可用。

## 功能

- **文档解析**：txt / md 上传或粘贴；docx 用标准库 `zipfile` + XML 解析（无重依赖）；条款按「第X条 / 一、 / 1.1」编号切分，无编号时按段落切分；抽取金额、百分比、日期、期限等实体。
- **风险标注（双路）**：
  - 规则引擎（可解释）：缺失必备条款（违约/争议/保密/解除/付款/交付/不可抗力）、模糊表述、单方权利、责任失衡、赔偿无上限、违约金比例过高、日滞纳金年化换算（含「千分之十」中文数字）、预付比例过高、账期异常、自动续期无通知、期限异常、知识产权一揽子转让、押金不退、单方管辖。每条含等级（low/medium/high/critical）、原文证据、依据与修改建议。
  - LLM 接口：DeepSeek（OpenAI 兼容）语义复核，输出结构化 JSON 并容错解析；无 Key 时离线 mock 给出同结构结果并明确标注来源。
  - 风险项可确认 / 驳回 / 重开 / 改级，人工结论在重跑审查时保留。
- **版本 diff**：条款级对齐（相似度贪心匹配 + 标题加成），分类新增/删除/修改/未变，修改条款给出字符级增删片段高亮（`difflib`）。
- **批注协作**：条款级批注、回复（继承父批注条款）、解决/重开状态、`@提及` 解析。
- **报告导出**：Markdown / HTML 审查报告（风险汇总与详情、条款清单、批注、审计摘要）。
- **权限与审计**：owner / reviewer / viewer 三级权限矩阵（演示用 `X-Role`/`X-User` 请求头 + 前端角色切换，非生产鉴权）；所有写操作写入审计日志。
- **持久化**：SQLite（标准库），合同/版本/条款/风险/批注/审计六表；首次启动自动种子 2 份虚构示例合同（其中 1 份含 v1→v2 修订版可直接看 diff）。

## 架构

```
static/                  原生前端（列表/详情/高亮/批注/diff/导出/角色切换）
contract_review/
  parser.py              txt/md/docx 解析、条款切分、实体抽取
  rules.py               可解释规则引擎 + 健康分汇总
  llm.py                 DeepSeek 客户端（环境变量）/ 离线 MockLLM / JSON 容错解析
  diffing.py             条款级版本 diff
  store.py               SQLite 持久化
  service.py             业务层：权限矩阵、审查编排、批注、审计、种子数据
  report.py              Markdown/HTML 报告生成
  server.py              标准库 http.server REST API（默认入口）
  fastapi_app.py         可选 FastAPI 入口（复用同一业务层）
  cli.py                 命令行离线审查
  samples.py             虚构示例合同 + 评测 ground truth
tests/                   unittest 45 个用例（含 HTTP 端到端）
eval/run_eval.py         规则引擎小样本评测
samples/                 示例合同文本文件
```

业务层（`service.py`）与传输层解耦：标准库 HTTP 与可选 FastAPI 共用同一服务，规则/LLM/diff 均为纯函数式模块便于单测。

## 快速开始（零依赖）

需要 Python 3.10+，无需安装任何包：

```bash
python3 -m contract_review
# 打开 http://127.0.0.1:8765
```

环境变量：`PORT`（默认 8765）、`HOST`、`CONTRACT_DB`（SQLite 路径，默认 `contracts.db`）。

命令行离线审查一份文件：

```bash
python3 -m contract_review.cli samples/sample-2.txt
```

Docker：

```bash
docker build -t contract-review-platform .
docker run -p 8765:8765 contract-review-platform
```

可选 FastAPI 入口：`pip install -r requirements-optional.txt && uvicorn contract_review.fastapi_app:app`

## DeepSeek 接入说明

代码只从环境变量读取密钥，仓库内不含任何 Key：

```bash
export DEEPSEEK_API_KEY=你的密钥        # 不设置则自动离线 mock
export DEEPSEEK_MODEL=deepseek-flash   # 可选，默认值
python3 -m contract_review
```

调用方式：`POST https://api.deepseek.com/chat/completions`（OpenAI 兼容），系统提示要求只输出风险 JSON 数组；解析层剥离代码围栏并校验字段/等级，真实调用失败时自动降级 mock 并在审计日志记录原因。前端顶部与 `/api/health` 会显示当前 LLM 模式（deepseek / mock）。开发过程中已用真实 DeepSeek 做过 1 次短调用验证连通性（合同违约金风险问答，正常返回）。

## API 概览

请求头：`X-User`、`X-Role`（owner/reviewer/viewer，默认 viewer）。

| 方法 | 路径 | 说明 | 最低角色 |
|---|---|---|---|
| GET | `/api/health` | 健康检查 + LLM 模式 | viewer |
| GET | `/api/contracts` | 合同列表（含最新版风险计数） | viewer |
| POST | `/api/contracts` | 新建合同（JSON 文本）并自动审查 | owner |
| POST | `/api/contracts/upload?filename=&title=` | 上传 txt/md/docx 原始字节 | owner |
| GET | `/api/contracts/{id}?version_id=` | 详情：条款/风险/批注/版本/审计/汇总 | viewer |
| DELETE | `/api/contracts/{id}` | 删除合同 | owner |
| POST | `/api/contracts/{id}/versions` | 上传新版本并自动审查 | reviewer |
| POST | `/api/contracts/{id}/review` | 重跑审查（规则 + LLM/mock） | reviewer |
| POST | `/api/contracts/{id}/annotations` | 条款批注/回复（支持 @提及） | reviewer |
| POST | `/api/annotations/{id}/status` | 批注解决/重开 | reviewer |
| POST | `/api/risks/{id}/review` | 风险确认/驳回/重开/改级 | reviewer |
| GET | `/api/contracts/{id}/diff?from=&to=` | 条款级版本 diff | viewer |
| GET | `/api/contracts/{id}/report?format=md\|html` | 导出审查报告 | reviewer |

## 测试与评测结果（实测）

```bash
python3 -m unittest discover -s tests   # 45 个用例，全部通过
python3 eval/run_eval.py                # 写入 eval/results.json
```

覆盖：解析切分（编号/段落/docx/实体）、规则风险检出、条款 diff、批注回复与提及、权限矩阵、报告导出、mock LLM 与 JSON 容错、HTTP 端到端全流程（建合同→批注→处置风险→新版本→diff→导出）。

规则引擎小样本评测（**样本极小，仅作回归检查，不代表真实合同表现**）：2 份虚构埋点合同共故意埋入 17 个风险类别，规则引擎检出 17/17（类别召回 1.0，样本由作者自编、自评，存在过拟合）；干净对照合同 0 项误报；示例 1 从 v1（14 项风险、健康分 40）修订到 v2（0 项规则风险、健康分 100）。健康分是按等级加权扣分的启发式指标，非专业评级。

## 局限性

- 规则引擎为关键词/正则启发式，对同义改写、跨条款引用、附件条款的理解有限；LLM 复核可补充但输出需人工确认。
- 权限为演示级请求头角色，无真实登录/会话/多租户隔离；生产化需接鉴权与行级权限。
- docx 仅抽取正文段落，不处理表格、批注、修订痕迹；不支持 PDF/OCR。
- 条款切分对非常规编号（如附件、签署页）可能产生伪条款；健康分与阈值（违约金 20%、账期 180 天等）为经验值。
- 单机 SQLite + 标准库 HTTP，适合演示与小规模使用，未做并发压测与水平扩展。

## License

MIT
