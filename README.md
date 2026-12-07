# CIO-261206 · 情报员（CIO）抓取脚本

## 这个仓库是什么

信息流水线里「情报员」（现在是 CIO，Grok Bot）每天收集资讯用的抓取脚本，加上 26-11 试运行期间的存档。
规则、关注点和每天怎么用脚本的结果，以 Notion 里的《情报员指南》《情报员 · 来源和关注点》为准，这里只放代码和存档。

## 脚本怎么跑

依赖：Python 3；`beautifulsoup4`（必需）；`feedparser`（RSS 源要用，没装的话 RSS 源会报 FAIL）；`brotli`（可选，只有遇到 br 压缩的网页才用）。

```
pip install beautifulsoup4 feedparser brotli
python3 fetch_items.py --since 2026-11-21T20:34:00Z   # 只要这个时间点（UTC）之后的
python3 fetch_items.py --days 3                       # 只要最近 3 天的（不给参数时默认 3 天）
python3 fetch_items.py --only polymarket,kalshi       # 只跑这几个源，结果写到 items-partial.jsonl，不动 state
python3 fetch_items.py --out my.jsonl --no-state      # 换输出文件；不更新 state
```

- `--since`：精确起点（ISO 时间）。给了就按它过滤，没有发布时间的条目只留第一次见到的链接。
- `--days N`：没给 `--since` 时，按最近 N 天过滤。
- 活动源（Luma、Eventbrite、Cerebral Valley）和数据点不按时间过滤。

**输出：** `items.jsonl`，每行一个 JSON：`src`（源）、`title`、`link`、`time`（ISO 时间或 null）、`kind`（`item` = 新闻 / 帖子 / 活动；`data` = 价格、利率等数据点），另有 `first_seen`、`new`，数据点变了会带 `prev`（上次的值）。发布时间在未来的（例如预排期的文章）会把时间清空并加 `time_note`。

**结束时每个源打印一行状态：**

- `ok`：有条目。
- `QUIET`：解析到了，但都不在时间窗内 = 没有新内容（周末 arXiv 返回 0 条也算 QUIET，属正常）。
- `EMPTY`：一条都没解析出来 = 疑似坏了。
- `FAIL`：请求或解析出错，后面跟错误原因。

最后一行是总数：`TOTAL n items from 有响应的源数/源总数 sources -> 输出文件`。

不在脚本里的源：只能用网页读取的（Reddit、BLS、FRED）和 X 上的源，取法见 Notion《情报员 · 来源和关注点》。

**注意：** 脚本里的输出和 state 路径目前写死为 `/workspace/cio-digest/...`。clone 到别的目录时，先把 `main()` 里的 `outp` 和 `st_dir` 改成仓库所在目录（或 clone 到 `/workspace/cio-digest`）。

## state 目录

每次完整运行（没加 `--no-state`、没用 `--only`）都会更新：

- `state/seen_links.json`：见过的链接和第一次见到的时间。没有发布时间的源靠它判断「新」。
- `state/last_data.json`：上次的数据点，用来给这次的数据点填 `prev`。
- `state/health.jsonl`：每个源每次运行的状态（ok / QUIET / EMPTY / FAIL），用来看哪个源连续坏了。

换人接手时把 state 一起带上，否则第一次运行会把所有没有时间的条目都当成新的。

## 其余文件：26-11 试运行存档

- `2026-11-21-pm.md`、`2026-11-22.md`、`2026-11-23.md`、`2026-11-24.md`：试运行时发给 Luna 的日报（26-12-06 已登记进 Notion 收件箱）；`2026-11-22-draft.md` 是 11-22 的草稿。
- `observations.md`：观察台账（当时用来去重和记后续）；`feedback.md`：Luna 当时的反馈；`weekly-recap-template.md`：当时「周日 5 行周回顾」的模板草稿（没用上）；`route-check-2026-11-21.md`：11-21 对不走脚本的那些信源路线（网页读取、X）做的试跑检查。
- `items*.jsonl`：几次运行的原始输出和备份。
- `parsetest/`：调解析器时存的网页快照（`raw/*.html`）、旧版脚本和信源清单、小工具。

这些只是存档，不再更新；现行规则看 Notion。
