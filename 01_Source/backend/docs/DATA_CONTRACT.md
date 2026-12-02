> B原交付/算法参考：只描述V1模块；当前V2、真实20人结果和复查请读根目录说明。历史性能数字仅为当时本机测量，不是所有环境承诺。

# 数据契约与 A 交付包对接验收

> 目标：**A 交付一份来源清楚、字段统一、B 能直接读取做推荐、C 能直接展示的数据；缺失信息有统一处理方式，不会导致程序报错。**
> 本文档前 5 节是 B 侧数据接口的全部约定，第 0 节记录 **2026-11-26 对 A 正式交付包的实际对接结果**。

---

## 0. 对接状态：A 的正式数据已通过验收 ✅

| 项 | 结果 |
|---|---|
| 数据文件 | `A交付包/A交付包/works.json`（UTF-8 JSON 数组，4000 部） |
| 校验命令 | `python -m recsys validate`（默认数据源已指向该文件） |
| 体检结果 | 4000 条记录 → **4000 部作品、0 错误、3 条说明性警告**、维度未标注 0 部 |
| 类别分布 | 真人电影 1841 / 真人剧集 1534 / 动画剧集 400 / 动画电影 225，与 A 的 `quality.json` 完全一致 |
| 缺失口径 | `languages` 4000 全缺、`regions` 缺 82、`directors` 缺 1524、`cast` 缺 304、`tmdb_score` 缺 96，与 A 的统计逐项一致；均收敛为空值，不报错 |
| 数据指纹 | 见 `artifacts/build_manifest.json` 与 `outputs/experiment_manifest.json` |
| 评测种子 | `jw_tm92641` Inception / `jw_ts4` Breaking Bad / `jw_tm134967` How to Train Your Dragon 2 / `jw_ts11188` The Flash，均可在 4000 部中定位 |
| 中文别名 | 搜索「绝命毒师」→ `jw_ts4`（`aliases` 字段），与 A 的交接说明一致 |

### 真实字段名 → B 规范字段（本次实际映射）

| A 的字段 | B 规范字段 | 特别处理 |
|---|---|---|
| `work_id` / `title` / `aliases` | 同名 | 搜索同时匹配标题与别名 |
| `form` | `form` | `电影` / `剧集` |
| **`medium`** | **`presentation`** | A 用 medium 表示表现形式（真人/动画）。B 按**取值内容**判定维度，不靠列名猜；若别的数据源用 medium 存形态，会自动反向判定 |
| **`category`** | **`category`（组合类别）** | 「真人电影 / 动画剧集」只作维度推断依据，**不混进 genres** |
| `genres` | `genres` | 英文题材归一到中文受控词表；`animation` 属维度词，按三维分离规则移出（625 处） |
| `synopsis` / `keywords` | 同名 | 英文原文；`english` 分词器做整词 + 轻量词干，中英双语概念词典做语义扩展 |
| `regions` / `languages` | `region` / `language` | 数组取首个标准值；空数组收敛为空字符串，不产生假覆盖率 |
| `directors` / `cast` | `people.director` / `people.cast` | 数组原样保留 |
| `imdb_score` / `tmdb_score` | `ratings[]` | 分别保存为 `IMDb` / `TMDB` 两条评分，不预先平均 |
| `imdb_votes` | `rating_votes` | **只与 IMDb 分数配对**，TMDB 不继承票数（遵循 A 的口径） |
| `imdb_id` | `external_id` + `work.extra` | 与 `work_id` 严格区分，避免被别名误判成主键 |
| `source_url` / `detail_url` / `source_name` / `source_id` / `retrieved_at` | `source` + `work.extra` | 数据集入口与 IMDb 作品核验入口都保留给 C |
| —（A 未提供） | `series` | B 从标题中的续集编号 / 冒号副标题**保守派生 227 部**（至少两部共享同一 base 才赋值），用于同系列抑制与「系列扎堆」指标；不改动 A 的源数据 |

### 3 条说明性警告（均非数据错误）
1. `Manhunt` 同名同年两条，按 A 的规则都保留并标记；
2. `series` 由 B 派生（见上表）；
3. `genres` 中 625 处 `animation` 维度词按三维分离规则移出，属既定口径差异。

体检报告：`outputs/validation_report.json` / `artifacts/validation_report.json`（含完整 `column_mapping` 与 `column_inferences`）。

---

## 0.1 一句话结论

**给一个文件就行**，CSV / JSON / JSONL / SQLite / 整个目录都支持，列名中英文都认，字段缺失不报错。
B 侧会自动完成列名映射、类型清洗、维度拆分、ID 兜底，并输出一份体检报告。

```bash
# A 交付后，B（或 A 自己）跑这条命令即可确认数据是否可用
python -m recsys validate --data "你的数据文件.csv"

# 通过后正式构建
python -m recsys build --data "你的数据文件.csv"
```

体检报告在 `outputs/validation_report.json`，包含字段覆盖率、类别分布、缺失情况、重复 ID、维度混用警告、错误清单。

---

## 1. 三个必须统一的口径

### ① 作品 ID（`work_id`）
- 唯一、稳定、字符串；**搜索结果、详情页、推荐结果、网页跳转全部用同一个 ID**。
- 强烈建议 A 显式提供。若没有，B 会用 `标题 + 年份` 生成稳定 ID `w_xxxxxxxxxxxxxxxx` 并给出警告。
- 建议直接用「来源名 + 原始 ID」，例如 `douban_1292052`，便于追溯。

### ② 分类规则（三维分离，最容易出错的地方）

| 维度 | 规范字段 | 受控取值 | 说明 |
|---|---|---|---|
| 作品形态 | `form` | `电影` / `剧集` | 整部作品为单位，首版不推荐单集 |
| 表现形式 | `presentation` | `真人` / `动画` | 与形态正交 |
| 内容类型 | `genres` | 科幻 / 悬疑 / 爱情 / 动作 / 剧情 …（可自由扩充） | **只放题材，不放形态/表现形式** |

- **展示类别 = 形态 × 表现形式**，共四类：`真人电影`、`动画电影`、`真人剧集`、`动画剧集`。
- **同类推荐** = 两部作品 `form` 与 `presentation` 都相同；**跨类推荐** = 组合不同。
- ❌ 不要写成 `genres = ["电影", "动画", "科幻"]` —— 这会把三个维度混在一起。
- ❌ 不要把「动画电影」当作一个内容类型。
- ✅ 若现有数据里确实只有一列混合值（如 `类型 = "动画电影"`），B 会自动拆成 `form=电影, presentation=动画` 并在报告里给出警告；但**强烈建议 A 在交付前就拆好**，结果更干净。

### ③ 推荐结果格式
B 返回的每条推荐至少包含 `work_id`、`score`、`reason`。A 组织评测时可直接用这三列做记录表。

---

## 2. 字段表

**只有 `work_id` + `title` 是硬性要求**（缺失也能兜底，只是会警告）。其余字段越多，推荐质量与详情页越完整。

| 规范字段 | 类型 | 用途 | 常见列名（自动识别，不区分大小写/空格/下划线/括号） | 缺失时 |
|---|---|---|---|---|
| `work_id` | str | 唯一识别与搜索 | 作品ID、id、movie_id、item_id、douban_id、tmdb_id、编号 | 生成稳定 ID |
| `title` | str | 展示、搜索 | 名称、片名、标题、中文名、title、name | 用占位标题 |
| `aliases` | list | 别名搜索 | 别名、又名、其他名称、aka、alternate_titles | 空列表 |
| `form` | str | 分类规则 | 作品形态、形态、work_form、movie_or_series | 从混合值/标题推断，仍未知则记「未知」 |
| `presentation` | str | 分类规则 | 表现形式、表现、真人动画、is_animation、**medium** | 形态明确时按「真人」兜底并警告 |
| `category` | str | 组合类别（只作维度推断） | category、组合类别、display_category | 空串 |
| `genres` | list | 相似计算、筛选 | 内容类型、题材、类型、分类、genre、categories | 空列表 |
| `synopsis` | str | **文本向量、推荐理由** | 简介、剧情简介、描述、梗概、description、overview、plot | 空串 + 警告（特征退化到标签） |
| `keywords` | list | **基础方案、推荐理由** | 关键词、标签、主题词、tags、topics | 空列表 |
| `year` | int | 展示、筛选、多样性分析 | 年份、上映年份、首播年份、release_date、上映时间 | None |
| `region` | str | 展示、筛选 | 地区、国家、产地、country、area | 空串 |
| `language` | str | 展示 | 语言、语种、lang | 空串 |
| 制作人员 | list | 详情展示、共同主创理由 | 导演 / 编剧 / 主演 / 制片（director/writer/cast/producer） | 空 |
| `rating` + `rating_votes` | float / int | 口碑背景 | 评分、来源评分、douban_score、评分人数、votes | 空 |
| `source_name` / `source_id` / `source_url` / `fetched_at` | str | **追溯与核验** | 来源名称、原始ID、链接、获取时间 | 空 |
| `series` | str | 同系列抑制、理由 | 系列、所属系列、franchise、collection | 空串 |
| `runtime` / `poster_url` | str | 展示 | 时长、集数、海报、封面、poster | 空串 |

未识别的列**不会丢弃**，会原样保留到 `work.extra`，方便后续扩展或 C 展示。

### 字段值写法（都很宽松）
- **列表**：Python list、JSON 字符串 `["科幻","悬疑"]`、或 `科幻、悬疑` / `科幻,悬疑` / `科幻;悬疑` / `科幻|悬疑` 都行。
- **评分**：`8.5`、`8.5/10`、`8.5分`、`85%`、`{"score":8.5,"votes":1234,"source":"豆瓣"}` 都行；统一归一化到 0–10，原始值保留在 `raw_score`。**不同来源的评分分别保存**，不会预先平均。
- **评分人数**：`123456`、`12.3万`、`1,234` 都行。
- **年份**：`2019`、`2019-05-01`、`首播于 2008 年` 都行。
- **多来源评分**：可以放多列（如 `豆瓣评分`、`IMDb评分`），B 会分别保存成多条 `Rating`。

---

## 3. 最小可用示例

### CSV（`utf-8-sig`，推荐用这个编码避免 Excel 打开乱码）

```csv
作品ID,名称,别名,作品形态,表现形式,内容类型,简介,关键词,年份,地区,导演,主演,来源评分,评分人数,来源名称,来源ID,链接,获取时间,系列
douban_1292052,深海回响,Deep Echo、深海回声,电影,动画,奇幻、剧情,少女在海边小镇误入另一个世界，为找回名字与家人展开旅程,异世界、成长、身份,2001,日本,宫崎骏,柊瑠美、入野自由,9.4/10,210.3万,豆瓣,1292052,https://example.org/1292052,2026-11-21,
douban_1300001,雾中证词,雾中证词 国际版,剧集,真人,悬疑、犯罪,一名老警察在整理旧案卷时发现二十年前的证词被改写,悬疑、真相、调查,2018,中国大陆,林见微,白榆、宋原,8.2,32万,豆瓣,1300001,https://example.org/1300001,2026-11-21,迷雾系列
```

### JSON

```json
{
  "works": [
    {
      "work_id": "douban_1292052",
      "title": "深海回响",
      "aliases": ["Deep Echo", "深海回声"],
      "form": "电影",
      "presentation": "动画",
      "genres": ["奇幻", "剧情"],
      "synopsis": "少女在海边小镇误入另一个世界……",
      "keywords": ["异世界", "成长", "身份"],
      "year": 2001,
      "region": "日本",
      "people": {"director": ["宫崎骏"], "cast": ["柊瑠美", "入野自由"]},
      "ratings": [
        {"source": "豆瓣", "score": 9.4, "votes": 2103000, "url": "https://example.org/1292052"},
        {"source": "IMDb", "score": 8.6, "votes": 800000}
      ],
      "source": {"name": "豆瓣", "source_id": "1292052",
                 "url": "https://example.org/1292052", "fetched_at": "2026-11-21"},
      "series": ""
    }
  ]
}
```

> JSON 结构也支持顶层直接是数组、`{"data": [...]}`、`{"items": [...]}`、或以 ID 为键的字典。

---

## 4. 分类词表与自定义

`config/taxonomy.json` 是 B 侧的受控词表，包含：
- `form` / `presentation` 的中英文别名；
- `genre_aliases`（题材归一，如 `sci-fi → 科幻`）；
- `region_aliases`（地区归一）；
- `people_roles`（导演/编剧/主演/制片的列名归一）；
- `concept_aliases`（**主题概念词典**，如「人工智能 / 仿生人 / 机器意识 / AI」归为同一概念，用于跨类语义关联与推荐理由）；
- `stopwords`。

A 若有自己的题材体系，把新词加进 `genre_aliases` 即可，不需要改 B 的代码。概念词典越贴合数据，跨类推荐与推荐理由越准 —— 建议 A 与 B 一起过一遍这份词典。

---

## 5. 验收清单（A 与 B 共同确认）

2026-11-26 对 A 的 `works.json` 逐项核对结果：

- [x] `python -m recsys validate` **错误数为 0**（4000 条全部解析成功）；
- [x] `category_distribution` 覆盖四类且数量与 A 的 `quality.json` 逐项一致（1841 / 1534 / 400 / 225）；
- [x] `form` / `presentation` / `genres` 三维没有混用；`column_mapping` 中 `medium→presentation`、
      `category→category`、`genres→genres` 均由取值判定确认；
- [x] `work_id` 4000 个无重复、无缺失；`imdb_id` 单独保留，不误当主键；
- [x] `synopsis` 100%、`keywords` 100%、`genres` 99.2%（34 部原本只有 `animation` 一个标签）；
- [x] 来源名称 / 原始 ID / 数据集链接 / IMDb 详情页 / 获取时间全部保留；
- [x] `build` 后 `artifacts/works.json` 可被 C 直接读取；中文别名搜索「绝命毒师」命中 `jw_ts4`。

> 若 A 后续更新数据，请重跑 `validate` 并对比 `data_fingerprint`；候选集与理由缓存都绑定指纹，会自动失效。

### 已知会被自动纠正、但仍建议 A 修的情况
| 情况 | B 的处理 | 报告里的提示 |
|---|---|---|
| `form = "动画电影"` | 拆成 `电影` + `动画` | 「form 字段为混合值，已拆分」 |
| `genres` 里混入「动画」「电影」 | 移出 genres，补到 presentation/form | 「内容类型中混入了维度词」 |
| `presentation` 缺失但形态明确 | 按「真人」兜底 | 「表现形式缺失，按真人兜底」 |
| 简介缺失 | 空串，特征退化到标签/关键词 | 「简介过短或缺失」 |
| `work_id` 缺失 | 用标题+年份生成稳定 ID | 「已生成稳定 ID」 |
| 同名同年两条 | 都保留，标记疑似重复 | 「疑似重复作品」 |

---

## 6. 数据更新与重建成本

按任务书的阶段划分，本项目已走完「几十条样例 → 正式 4000 部」：
`sample40.json` 用于早期联调，`works.json`（4000 部）已锁定为正式实验与展示的唯一版本，
三种方案使用同一数据指纹、同一种子（42）、同一展示数量（每栏 5 部）。

B 侧的候选集是**离线预计算**的，数据每次更新都要重跑：

```bash
python -m recsys validate          # 体检
python -m recsys build             # 4000 部约 2–3 分钟，产出 features.pkl / neighbors.json
python -m recsys experiment        # 重跑对比实验
python -m recsys deliver           # 重生成 B 交付包
python scripts/export_api_samples.py  # 重生成给 C 的固定样例
```

`artifacts/build_manifest.json`、`outputs/experiment_manifest.json` 与
`B交付包/evaluation/delivery_manifest.json` 都记录数据指纹与工作簿 SHA-256，
B / C / A 可据此确认当前用的是哪一版数据，避免「数据和程序接不上」。
若启用了 LLM 润色，换数据后还需重跑一次 `polish-reasons`（缓存绑定指纹，旧文案会自动失效）。
