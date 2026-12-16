# 国家队 ETF 持仓与份额观察

一个以**公开披露数据、来源追溯和数据质量核验**为核心的 ETF 观察看板。覆盖宽基 ETF 份额、份额变化、净值估算净申购金额，以及基金定期报告前十名持有人。

项目使用 Python 标准库、SQLite 和原生 HTML/CSS/JavaScript，无第三方 Python 依赖，无需构建前端。

> **重要口径**：ETF 份额变化和按净值估算的净申购金额不等于“国家队买卖”。只有定期报告中披露的持有人名称、持有份额及占比，才作为持有人证据展示。缺失数据保留为 `null`，不会按零处理。

## 在线访问

- 看板：<https://jiyukong.github.io/etf-national-team-watch/>
- 仓库：<https://github.com/JIyukong/etf-national-team-watch>

## 1. 直接查看已有看板

仓库已经提交 `web/data/data.js`，其中包含最近一次导出的数据。无需安装依赖、启动后端或准备数据库。

克隆项目：

```bash
git clone https://github.com/JIyukong/etf-national-team-watch.git
cd etf-national-team-watch
```

启动静态文件服务：

```bash
python3 -m http.server 8000 --directory web
```

浏览器打开：

```text
http://127.0.0.1:8000
```

按 `Ctrl+C` 停止服务。也可以直接打开 `web/index.html`，但不同浏览器对本地脚本的限制不同，推荐使用上述 HTTP 方式。

## 2. 环境要求

- Python 3.10 及以上；推荐 Python 3.12。
- 能访问上海证券交易所、深圳证券交易所、东方财富、新浪基金等公开网站。
- 不需要 API Key，不需要安装 `requirements.txt`。

检查 Python：

```bash
python3 --version
```

## 3. 离线重建固定参考快照

`data/reference_snapshot.json.gz` 随仓库提交，包含项目整理的固定参考数据。该命令只读取本地快照，不发起网络请求：

```bash
python3 -m etf_watch seed
```

执行后会：

1. 创建或更新 `data/etf_watch.db`；
2. 导入 ETF 清单、份额和持有人参考记录；
3. 执行来源交叉核验；
4. 重新生成 `web/data/data.js`。

如果发现重大份额冲突或持有人不一致，命令退出码可能为 `1`，同时仍会导出看板。具体冲突和异常记录可在数据库的 `checks`、`runs` 表及页面“数据质量”区域查看。

## 4. 联网更新数据

### 常规更新

```bash
python3 -m etf_watch update
```

默认获取截至今天、过去 45 天的数据。若数据库为空，会先导入随项目提供的固定参考快照，再抓取公开数据，因此**不需要先执行 `seed`**。

指定日期范围：

```bash
python3 -m etf_watch update --start 2026-12-01 --end 2026-12-16
```

日期格式为 `YYYY-MM-DD`。日期范围包含周末，程序会保留来源返回的实际交易日记录；交易所无数据或网络失败时会记录错误。

### 同时更新定期份额和前十名持有人

```bash
python3 -m etf_watch update --holders
```

该模式还会抓取东方财富定期报告份额、新浪基金最近两期前十名持有人，并执行定期份额对账。请求数量更多，耗时更长。

默认抓取最近两期持有人报告，也可以增加期数：

```bash
python3 -m etf_watch update --holders --periods 4
```

调整请求间隔，例如每次请求暂停 `0.3` 秒：

```bash
python3 -m etf_watch update --pause 0.3
```

### 更新后的结果

- SQLite 数据库：`data/etf_watch.db`，已被 `.gitignore` 排除。
- 看板数据：`web/data/data.js`，需要提交后才能更新 GitHub 仓库中的快照。
- 运行记录：数据库 `runs` 表。
- 校验结果：数据库 `checks` 表及看板质量区域。

即使部分来源失败，程序也会导出当前已核验的数据。只要存在采集错误，`update` 的退出码就是 `1`，便于自动化任务识别“部分成功”，而不是把缺失数据当作零。

## 5. 从 SQLite 重新导出

如果数据库已经存在，只想重新生成前端数据，不需要联网：

```bash
python3 -m etf_watch export
```

自定义导出位置：

```bash
python3 -m etf_watch export --output /tmp/etf-data.js
```

## 6. 使用其他数据库路径

全局参数 `--db` 必须放在 `seed`、`update` 或 `export` 子命令之前：

```bash
python3 -m etf_watch --db /tmp/etf-watch.db update --start 2026-12-01
```

下面这种写法不正确：

```bash
python3 -m etf_watch update --db /tmp/etf-watch.db
```

查看全部命令和参数：

```bash
python3 -m etf_watch --help
python3 -m etf_watch update --help
```

## 7. 运行测试

```bash
python3 -m unittest discover -s tests
```

测试覆盖数值解析、交易所载荷、持有人占比、数据库迁移与重复写入、份额变化计算和导出逻辑。

## 8. GitHub Actions 自动更新与发布

工作流文件：`.github/workflows/update-data.yml`。

- 每个工作日 UTC `11:00`，即北京时间 `19:00` 定时运行。
- 也可在仓库 **Actions → update-data → Run workflow** 手动运行。
- 手动运行时，`holders` 保持不勾选只更新日常份额和净值；勾选后同时更新定期份额和持有人。
- 数据库通过 Actions cache 保存；`web/data/data.js` 有变化时由 `github-actions[bot]` 提交到 `main`。
- 随后将 `web/` 发布到 GitHub Pages。

首次配置或 Fork 后需要：

1. **Settings → Pages**：将 Source 设置为 **GitHub Actions**。
2. **Settings → Actions → General → Workflow permissions**：选择 **Read and write permissions**，允许机器人提交数据快照。
3. 手动运行一次 `update-data` 工作流。

若采集来源部分失败，工作流仍会提交并发布最后一份已生成的快照，最后通过失败状态和警告提示检查采集日志，避免整个看板因单一来源异常而无法访问。

## 9. 数据来源

| 来源 | 用途 |
| --- | --- |
| 上海证券交易所 ETF 规模数据 | 沪市日度份额，原始单位由万份换算为份 |
| 深圳证券交易所基金规模数据 | 深市日度份额，原始单位由万份换算为份 |
| 东方财富 | 单位净值、定期报告期末总份额 |
| 新浪基金 | 定期报告前十名持有人及占比 |
| `wwww1998/national-team-etf-flow` | 第三方宽基日度份额参考快照 |
| `H-Jett/etf-radar` | 份额及持有人交叉核验 |
| `kitaki-Ciallo/etf-national-tracker` | 持有人名称、份额和占比逐条核对 |

第三方参考项目均固定到具体提交，来源地址和提交号见 `etf_watch/reference.py`。参考数据不会覆盖交易所直采记录；不同来源分别保存。

## 10. 数据口径与已知限制

- **份额变化**：当前有效份额与该基金上一有效份额之差，不要求两只基金使用相同的上一日期。跨多个自然日时，页面会标记 `multi_day`。
- **净申购估算**：`份额变化 × 可用单位净值`，只是按净值估算的金额，不是实际申购赎回流水，也不区分投资者身份。
- **公司行为**：份额大幅变化可能来自拆分、合并等公司行为。系统对异常比例做疑似标记，不直接解释为资金买卖。
- **持有人数据**：来自季度、半年度或年度报告，存在披露滞后；前十名持有人不能代表全部持仓，也不能据此推断交易日实时买卖。
- **占比异常**：原始披露值与重算结果不一致时保留 `raw_ratio`，并将记录标记为无效或待核查，不静默修改原值。
- **来源缺口**：交易所连接失败、历史日期无记录或净值缺失时，相应字段为空。不同来源、报告期和日期的数据不会强行对齐。

## 项目结构

```text
etf_watch/          采集、解析、校验、存储和导出
tests/              自动化测试
web/                静态看板及已提交的数据快照
data/               固定参考快照；本地 SQLite 数据库不入库
.github/workflows/  定时更新和 Pages 发布工作流
```
