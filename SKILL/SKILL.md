---
name: daily-arxiv-ai-enhanced
version: 0.2
description: 查询最近一期 arXiv 论文或按 GitHub、Hugging Face 热度和增速筛选多日榜单。
---

# arXiv 论文查询

在仓库根目录运行以下命令。页面通过 JavaScript 生成 JSON，需要 Node.js 和 Puppeteer。
脚本在缺少 Puppeteer 时会通过 npm 安装它。第二个参数可设置超时毫秒数，默认 60000。

```bash
base="https://wbcbugfree.github.io/daily-arXiv-ai-enhanced/"
# 最近一期的全部论文，沿用原有 JSON 结构
bash SKILL/scripts/fetch.sh "${base}?json=all"
# 最近 7 天热度最高的 20 篇论文
bash SKILL/scripts/fetch.sh "${base}?days=7&sort=heat&top_k=20"
# 近 14 天 cs.CL 中热度至少 25 的论文，按增速排序
bash SKILL/scripts/fetch.sh "${base}?days=14&category=cs.CL&sort=rising&min_heat=25&top_k=15"
# 最近一期中匹配关键词或作者的论文
bash SKILL/scripts/fetch.sh "${base}?category=cs.IR&keywords=graph,retrieval&author=Smith"
```

| 参数 | 说明 |
|---|---|
| `json=all` | 最近一期的全部论文 |
| `category` | 限定 arXiv 分类。热度查询也会匹配论文的交叉分类 |
| `keywords` | 标题或摘要关键词，多个用逗号分隔 |
| `author` | 作者名，多个用逗号分隔 |
| `days` | 以热度索引的 UTC 日期为终点，取最近 N 个自然日内可跟踪的论文。当前窗口允许 1 至 14 天 |
| `sort` | `heat` 按热度，`rising` 按增速，`default` 保持数据顺序。API 不读取个人偏好，`smart` 按热度排序 |
| `min_heat` | 热度下限，范围 0 至 100 |
| `top_k` | 完成筛选和排序后最多返回的篇数，正整数 |

出现 `days`、`sort`、`min_heat`、`top_k` 任一参数即启用热度查询，默认按热度排序。
省略 `days` 时读取最近一期的全部论文，包括暂无热度的论文。
先按分类筛选，再匹配关键词或作者，最后应用热度下限、排序和篇数限制。
未指定关键词和作者时不按偏好过滤。特殊字符需按 URL 编码。

响应包含 `category`、`author`、`keywords`、`count`、`papers`。
热度查询额外返回查询条件及 `updated_at`，每篇论文附带 `topics`、`heat` 和 `links`。
`heat` 为 null 代表暂无指标。若 `heat.estimated` 为 true，增长值属于首次观测估算。
无匹配时返回空数组。热度数据不可用或参数无效时，JSON 包含 `error`，脚本以非零状态退出。
