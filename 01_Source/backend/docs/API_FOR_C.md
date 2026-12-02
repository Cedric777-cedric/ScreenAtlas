> B原交付/算法参考：只描述V1模块；当前V2、真实20人结果和复查请读根目录说明。历史性能数字仅为当时本机测量，不是所有环境承诺。

# 网站集成接口说明（B → C 同学）

> 目标：**C 用少量样例数据就能先把页面搭起来，不等完整数据、不等推荐程序联调。**
> B 已把真实接口的响应冻结成固定样例文件，字段结构与线上完全一致。
> **A 的正式数据已到位**（4000 部真实作品，`work_id` 形如 `jw_ts4` / `jw_tm92641`），
> 下面的样例与 `data/sample/api_samples.json` 均已换成真实作品。

---

## 0. 不等任何东西，先搭页面

**`data/sample/api_samples.json`** 是 B 预先导出的固定样例响应（13 组接口样例，
基于真实作品 `jw_ts4` Breaking Bad，并含中文别名「绝命毒师」的搜索结果），
直接当 mock 数据用即可，字段结构和真实接口一模一样：

```js
// 前端开发阶段
import samples from './data/sample/api_samples.json';
const recommend = samples['GET /api/recommend?id=<id>&strategy=diverse&exploration=0.5&k=5'];
renderTwoLanes(recommend.lanes.same, recommend.lanes.cross);

// 联调阶段只改这一行
const recommend = await fetch(`${API}/api/recommend?id=${id}&strategy=diverse&exploration=0.5`)
  .then(r => r.json()).then(r => r.data);
```

样例里还包含 `exploration=0.0` 与 `exploration=1.0` 两组结果，可以直接演示「调整探索程度后推荐结果变化」。

---

## 1. 两种接入方式

### 方式 A：HTTP（推荐，前端独立）

```bash
python -m recsys serve --port 8000
```

默认 `http://127.0.0.1:8000`，已开启 CORS，前端直接 `fetch` 即可。零第三方依赖，不用装 Flask/FastAPI。

### 方式 B：Python 直连（若 C 用 Python 写后端 / 生成静态页）

```python
from recsys import RecommendationService
svc = RecommendationService()          # 自动加载 artifacts，没有就自动 build
result = svc.recommend("jw_ts4", strategy="diverse", exploration=0.5)
```

`RecommendationService` 的所有返回值都是纯 `dict/list`，可以直接 `json.dumps`。

---

## 2. HTTP 端点一览

所有响应外层统一为 `{"ok": true, "data": ...}`；出错为 `{"ok": false, "error": "..."}`，
并带 HTTP 状态码（400 参数错 / 404 找不到 / 500 服务异常）。

| 方法 | 路径 | 参数 | 用途 |
|---|---|---|---|
| GET | `/api/health` | — | 服务状态、作品数、向量后端、类别规则 |
| GET | `/api/search` | `q`(必填)、`limit`、`form`、`presentation` | **首页/搜索页**：支持名称、别名、模糊匹配 |
| GET | `/api/works` | `form`、`presentation`、`genre`、`region`、`keyword`、`year_from`、`year_to`、`limit`、`offset` | 作品列表与筛选，返回 `{total, items}` |
| GET | `/api/works/<id>` | — | **作品详情页**：名称、简介、分类、年份、地区、主创、多来源评分、来源链接、概念标签 |
| GET | `/api/categories` | — | 分类规则 + 四类分布 + 形态/表现形式/题材分布，可做折叠分类区 |
| GET | `/api/recommend` | `id` 或 `title`(必填其一)、`strategy`、`exploration`、`k`、`lanes`、`debug` | **两栏推荐 + 推荐理由**（核心接口） |
| GET | `/api/recommend/compare` | `id`、`k`、`exploration` | 三种方案并排结果，用于对比展示 |
| GET | `/api/explain` | `id`、`rec_id`、`lane`、`relevance` | 「点击查看推荐理由」的详细证据 |
| GET | `/api/strategies` | — | 三种方案的名称与中文标签 |
| POST | `/api/feedback` | JSON body（见下） | 记录「感兴趣 / 不感兴趣」 |
| GET | `/api/feedback/summary` | — | 反馈汇总（实验用） |
| GET | `/report` | — | 直接打开实验报告 HTML |

### 参数取值

| 参数 | 取值 |
|---|---|
| `strategy` | `baseline`（基础相似推荐）、`vector`（文本向量推荐）、`diverse`（向量+多样性重排，**默认**） |
| `exploration` | `0.0 – 1.0`，默认 `0.5`。0=只看相似，1=大胆发现。任务书说「时间不足使用固定几个档位」时，可用 `0 / 0.3 / 0.6 / 1.0` 四档 |
| `k` | 每栏返回条数，默认 **5**（与 A 的评测工作簿一致，可传 1–10） |
| `lanes` | `same,cross`（默认两栏都要），也可只传 `same` 或 `cross` |

示例：

```
http://127.0.0.1:8000/api/recommend?id=jw_ts4&strategy=diverse&exploration=0.5&k=5
```

---

## 3. 推荐结果结构（重点）

```jsonc
{
  "work_id": "jw_ts4",
  "title": "Breaking Bad",
  "category": "真人剧集",
  "strategy": "diverse",
  "strategy_label": "向量 + 多样性重排",
  "exploration": 0.5,
  "rules": {
    "same":  "同类 = 作品形态 + 表现形式 均相同（组合类别一致）",
    "cross": "跨类 = 组合类别不同；按主题/内容关联度排序",
    "dimensions": "作品形态、表现形式、内容类型分开存储，不混用"
  },
  "lanes": {
    "same":  { "label": "同类推荐", "rule": "...", "count": 5,
               "candidate_pool_size": 100, "items": [ /* 见下 */ ] },
    "cross": { "label": "跨类推荐", "rule": "...", "count": 5,
               "candidate_pool_size": 100, "items": [ /* 见下 */ ] }
  },
  "notices": [],
  "meta": {
    "backend": "concept", "elapsed_ms": 15.5, "lambda": 0.7,
    "candidate_source": "neighbor_index", "n_works": 4000,
    "data_fingerprint": "6b452c601ba6dbd5:5087682"
  }
}
```

### 单条推荐 `items[]`

```jsonc
{
  "work_id": "jw_tm455568",        // 唯一 ID，跳详情用这个
  "title": "Paddleton",
  "score": 0.7,                    // 最终排序分（多样方案经 MMR 重排）
  "reason": "两部作品均涉及「剧情」，但推荐作品采用真人电影形式。",
  "lane": "cross",
  "rank": 1,
  "relevance": 0.145,              // 原始内容相关度
  "diversity_gain": 1.0,
  "category": "真人电影",
  "evidence": [                    // 「点击查看推荐理由」用这个
    { "type": "shared_keyword", "label": "cancer",
      "detail": "关键词都包含「cancer」", "weight": 0.85,
      "source_field": "keywords" },
    { "type": "shared_genre", "label": "剧情",
      "detail": "内容类型都属于「剧情」", "weight": 0.8,
      "source_field": "genres" }
  ],
  "work": {                        // 卡片可直接渲染，不需要再请求详情
    "work_id": "jw_tm455568", "title": "Paddleton", "aliases": [],
    "category": "真人电影", "form": "电影", "presentation": "真人",
    "genres": ["剧情","喜剧"],
    "keywords": ["terminal","cancer","diagnosed","neighbors","emotional","unexpectedly"],
    "year": 2019, "region": "美国", "rating": 7.05,
    "ratings": [
      {"source":"IMDb","score":7.1,"votes":13791,"url":"..."},
      {"source":"TMDB","score":7.0,"votes":null,"url":"..."}
    ],
    "source": {"name":"JustWatch / Victor Soeiro","url":"...","source_id":"tm455568",
               "fetched_at":"2026-11-23T16:06:30Z"},
    "synopsis_short": "……", "synopsis": "……", "people": {...},
    "series": "", "poster_url": ""
  },
  "debug": { "reason_detail": {
    "shared_concepts": [], "shared_genres": ["剧情"], "shared_keywords": ["cancer"],
    "category_from": "真人剧集", "category_to": "真人电影",
    "relevance": 0.145, "diversity_gain": 1.0, "exploration": 0.5,
    "evidence": [ /* 同上，全量明细 */ ],
    "reason_source": "template",   // template | llm_cache | llm_live
    "polished_by": "none"          // 润色器名称；未启用润色时为 "none"
  } }
}
```

> 说明：A 的数据里 `keywords` 是英文原始词，而 `genres` 已映射成中文受控词。
> 因此**文案只用中文概念/题材词**，英文关键词保留在 `evidence[]` 里供「查看依据」，
> 避免中文句子里夹英文单词。

`reason_source` 标明文案来源：`template` = 零依赖模板（默认）；`llm_cache` = 离线预生成的润色文案；
`llm_live` = 实时润色（默认关闭）。**前端无需区分处理**，三种情况下 `reason` 都是可直接展示的字符串，
`evidence[]` 结构完全一致；该字段只用于答辩演示时说明来源。

### ⚠️ 三个容易踩的坑

1. **`items` 已按 `rank` 排好序**，请按数组顺序渲染，**不要用 `score` 二次排序**。
   `score` 是最终排序分（多样方案含 MMR 归一化），`relevance` 是原始内容相关度，两者量纲不同；
   前者用于展示/排序，后者用于实验指标。前端一般不必显示这两个数字。
2. **`notices` 一定要展示**。候选不足时不会报错，只会在这里给出「候选仅 N 部」或「没有符合条件的候选作品」提示。
3. **`work` 里已含卡片所需全部字段**，两栏列表不必逐条再请求 `/api/works/<id>`，避免 N+1 请求。

---

## 4. 前端页面对应实现建议

| 任务书要求 | 对应接口 / 字段 |
|---|---|
| 首页搜索页：搜索作品、展示搜索结果 | `/api/search?q=`，返回 `match_score`、`matched_field`、卡片 |
| 作品详情页：基础资料、简介、分类、来源信息 | `/api/works/<id>`（`source`、`ratings`、`concepts`、`category_key`） |
| 推荐区域：并排两栏 + 推荐理由 | `/api/recommend` 的 `lanes.same` / `lanes.cross`，每条的 `reason` |
| 类别筛选和探索程度控制 | `/api/works` 的 `form/presentation/genre` 过滤；`/api/categories` 给筛选选项；`exploration` 滑块 |
| 加载状态与异常提示 | 请求 pending 时显示骨架屏；`ok=false` 或 `notices` 非空时给出友好提示 |
| 推荐理由点击查看 | 展开 `evidence[]`（`label` / `detail` / `source_field`），或请求 `/api/explain` |
| 记录简单兴趣反馈 | `POST /api/feedback` |

### 探索程度滑块（固定档位版）

```js
const LEVELS = [
  {value: 0.0, label: '只看相似'},
  {value: 0.3, label: '轻微拓展'},
  {value: 0.6, label: '均衡探索'},
  {value: 1.0, label: '大胆发现'},
];
async function loadRecommend(workId, exploration) {
  showLoading();
  const r = await fetch(`${API}/api/recommend?id=${encodeURIComponent(workId)}`
    + `&strategy=diverse&exploration=${exploration}&k=8`);
  const body = await r.json();
  if (!body.ok) { showError(body.error); return; }
  hideLoading();
  renderTwoLanes(body.data.lanes.same, body.data.lanes.cross);
  (body.data.notices || []).forEach(showNotice);
}
```

### 兴趣反馈

```js
await fetch(`${API}/api/feedback`, {
  method: 'POST', headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({
    work_id: sourceId, rec_work_id: recId, interested: true,
    lane: 'cross', strategy: 'diverse', session: 'demo-2026', score: 5
  })
});
```

> 首版**不要求实时更新模型**：反馈只记录，刷新页面后推荐结果不变，这是预期行为。

---

## 5. 联调检查清单

- [ ] `/api/health` 返回 `status: "ok"`，`n_works > 0`；
- [ ] 搜索一个已知标题能命中，`matched_field` 为 `title` 或 `aliases`；
- [ ] 两栏都有结果，`same` 栏所有条目的 `category` 与当前作品相同，`cross` 栏都不同；
- [ ] 每条推荐都有非空 `reason` 和至少一条 `evidence`；
- [ ] 拖动 `exploration` 从 0 到 1，`cross` 栏条目顺序/内容发生变化；
- [ ] 传一个不存在的 ID，`ok=false` 且 HTTP 404，页面显示友好提示而不是白屏；
- [ ] 候选不足时展示 `notices`；
- [ ] `work_id` 在搜索、详情、推荐、跳转中完全一致。

---

## 6. 数据换成 A 的真实数据后

C **不需要改任何前端代码**：B 只需重跑 `python -m recsys build --data <A 的文件>` 并重启服务，
接口结构保持不变。唯一变化是 `work_id` 换成 A 的 ID 体系，以及某些作品可能缺字段
（缺字段统一为空值/空列表，前端请按空值渲染「暂无信息」，不要假设字段一定非空）。
