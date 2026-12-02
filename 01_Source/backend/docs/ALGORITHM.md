> B原交付/算法参考：只描述V1模块；当前V2、真实20人结果和复查请读根目录说明。历史性能数字仅为当时本机测量，不是所有环境承诺。

# 推荐算法说明与运行手册（B 同学交付文档）

> 对应任务书交付物「算法参数说明与运行说明」以及「对比实验数据、图表和典型案例」。
> 所有参数集中在 `config/default.json`，代码中不写魔法数字；本文出现的默认值均以该文件为准。

---

## 1. 总体架构：离线预计算 + 在线轻计算

任务书要求「为每部作品建立特征，提前计算并保存，减少展示时的等待」。实现分两段：

```
【离线 · python -m recsys build】
A 的数据 ─→ 多格式加载 ─→ 字段归一/清洗/校验 ─→ 三维分类规则
        ─→ 文本分词 + 字段加权文档 ─→ TF-IDF ─→ 语义向量后端
        ─→ 倒排索引 + 类别桶 ─→ 每作品 × 每方案 × 每栏的 Top-M 候选池
        ─→ artifacts/{features.pkl, works.json, neighbors.json, validation_report.json}

【在线 · python -m recsys serve / 程序调用】
work_id ─→ 读取该作品的候选池（O(1)）─→ 按 exploration 做 MMR 动态重排
        ─→ 生成推荐理由与证据 ─→ 返回两栏 JSON
```

在线阶段不做全库两两计算：本次 4000 部真实数据上，基础/向量方案约 **2 ms**，
MMR 重排约 **45 ms**（含 10 条理由与证据生成），均在百毫秒内。

---

## 2. 数据预处理

1. **字段归一**：列名别名映射（`contract.FIELD_ALIASES` 覆盖中英文常见写法），列表字段支持 list / JSON 字符串 / `、,，;；/|` 分隔，评分统一归一化到 0–10 并保留原始值，年份从任意日期串提取。
2. **三维分离**：`form`（电影/剧集）、`presentation`（真人/动画）、`genres`（题材）严格分开；混合值（如「动画电影」）自动拆分，混入题材的维度词自动移出并写入校验报告。
3. **文本构建**：按 `config.text.field_weights` 把标题、别名、简介、类型、关键词、主创、地区、系列拼成**字段加权词袋**：

   | 字段 | 权重 | 字段 | 权重 |
   |---|---|---|---|
   | keywords 关键词 | 3.0 | title 标题 | 2.0 |
   | genres 内容类型 | 2.5 | synopsis 简介 | 1.0 |
   | aliases 别名 | 1.0 | people 主创 | 0.6 |
   | series 系列 | 0.5 | region 地区 | 0.3 |

4. **分词**：本次配置 `english`（详见 config/default.json；也支持 `char_bigram`）；可切换 `jieba`（装了才生效）、`whitespace`，或注册自定义分词器。
5. **概念增强**：`config/taxonomy.json` 的 `concept_aliases` 把「人工智能 / 仿生人 / 机器意识 / AI」等不同措辞映射到同一概念 token（当前 26 个主题概念）。这是跨类推荐能找到「措辞不同但内容相关」作品的第一层保障。
6. **简介关键词**：按 IDF × 词频从简介抽取 Top-12 词，供基础方案使用（任务书明确要求「标签、关键词或简介关键词」）。

---

## 3. 三种推荐方案

> **三种方案共用的「单信号校正」**：粗排得到相关度后，若候选与种子**只有一个共享关键词**、
> 且没有共享题材 / 概念 / 主创 / 系列，则相关度 ×`recall.single_signal_penalty`（0.6）；
> 只有两个共享关键词、同样无其它印证时 ×0.85。动机是 A 的英文关键词存在一词多义，
> 孤证不足以支撑推荐（例：Breaking Bad 的 `chemistry` 指化学，约会节目里指两人火花）。
> 校正只调排序分，不删证据——`evidence[]` 仍保留该关键词，理由也可追溯到具体字段。

### 方案一 `baseline` · 基础相似推荐（可运行基线）

离散标签向量：把 `genres / keywords / 简介关键词 / 主创 / 年代 / 地区 / 形态 / 表现形式 / 概念` 编码成带前缀的标签（如 `genre:科幻`），用标签 IDF 加权、L2 归一化后取余弦相似度。

```
sim_baseline(a,b) = cos( tag_vec(a), tag_vec(b) )
tag 权重 = base_weight × IDF(tag)^tag_idf_power
```

特点：完全可解释、速度最快，但只能匹配字面相同的标签，无法发现措辞不同但内容相关的作品。

### 方案二 `vector` · 文本向量推荐（语义相关）

默认 `concept` 后端（零依赖）：

1. TF-IDF：`w(t,d) = (1 + log tf) × (log((1+N)/(1+df_t)) + 1)`，L2 归一化；过滤 `min_df` 与 `max_df_ratio`。
2. **语料共现扩展**：从全部作品里统计词与词的共现强度，为每个词取 Top-K 语义邻居，对文档向量做一阶平滑：

   ```
   v'(d) = normalize( v(d) + α · Σ_{t∈d} v_t · Σ_{u∈NN(t)} s(t,u) · e_u )
   ```
   `α = 0.35`，邻居数 4，每个文档取权重最高的 30 个词参与共现统计。
3. 相似度 = `cos(v'(a), v'(b))`；用倒排索引召回候选后再精排，避免 N² 全量计算。

可选后端（改 `representation.backend` 即可，主流程不动）：

| 后端 | 依赖 | 说明 |
|---|---|---|
| `concept` | 无（默认） | TF-IDF + 概念词典 + 共现扩展，稀疏、可追溯 |
| `lsa` | numpy | 对 TF-IDF 矩阵做截断 SVD（subspace iteration + QR），`dim=64`，得到低维潜在语义稠密向量 |
| `external` | 网络 | OpenAI 兼容 `/v1/embeddings` 接口，标准库 urllib，结果本地缓存 |
| `transformer` | sentence-transformers | 本地句向量模型 |

任何后端不可用都会**自动降级**到 `concept` 并在 `build_manifest.json` 记录原因，不会导致程序中断。

### 方案三 `diverse` · 向量 + 多样性重排（项目特色）

在方案二候选池上做 **MMR（最大边际相关）**：

```
score(d) = λ · rel_norm(d) − (1−λ) · max_{s∈S} red(d,s) − quota_penalty(d)
λ(e)     = 0.95 − 0.50 · e          # e = exploration ∈ [0,1]
red(d,s) = 0.35·cos_vec + 0.25·J(genres) + 0.20·J(keywords)
         + 0.10·1[同系列] + 0.10·J(主创)
```

- `rel_norm` 为候选池内 min-max 归一化，保证 λ 的含义在不同作品间稳定；
- `quota_penalty` 为软约束：同系列超过 1 部、跨类栏同一展示类别超过 2 部时该候选扣 0.35 分（可改为硬过滤）；
- 探索程度越大 λ 越小，越鼓励「此前没接触过的形态/主题」，现场演示时拖动滑块即可看到结果变化。

---

## 4. 两栏规则与推荐理由

### 两栏
- **同类**：`form` 与 `presentation` 组合完全相同；
- **跨类**：组合不同，按主题/内容关联度排序；
- 由 `category.same_fields` 驱动，可改为加入主内容类型；`cross_require_shared_dimension` 可要求至少共享一个维度。
- 统一排除当前作品、同名重复条目；候选不足时返回 `notices` 正常提示，不报错。

### 推荐理由（全部可追溯）
每条理由附 `Evidence{type, label, detail, weight, source_field}`，`source_field` 标明依据来自哪个真实字段：

| 证据类型 | 依据字段 |
|---|---|
| `shared_concept` | 简介/类型/关键词（概念词典映射） |
| `shared_keyword` / `shared_genre` | `keywords` / `genres` |
| `shared_people` / `shared_series` | `people.*` / `series` |
| `shared_synopsis_term` | `synopsis` |
| `category_shift` | `form`, `presentation` |
| `meta` / `score` | `year` / `region` / `ratings` |
| `content_similarity` | 兜底：文本向量相似度（明确说明依据） |

模板示例（任务书原话风格）：
> 「两部作品均包含悬疑和身份探索元素，但推荐作品采用动画剧集形式。」

模板理由不依赖任何外部服务，是默认且唯一的确定性输出。可选的大模型润色见 4.1 节。

#### 4.1 可选：大模型润色（默认关闭）

`reason.polish_provider=llm` 启用。目的是把模板句改得更自然，**不改变任何事实与排序**：

1. **离线预生成**：`scripts/polish_reasons.py` 批量调用真实推荐链路拿到模板理由，多条合并为一次
   OpenAI 兼容 `/v1/chat/completions` 请求，结果写入 `artifacts/reason_cache.json`；
   同时输出 `outputs/reason_polish_review.csv`（模板 / 润色 / 校验结果 / 证据）供人工复核。
2. **在线只读缓存**：推荐时按 `hash(模板, 作品对, 栏位, 探索程度, 证据, 模型)` 查缓存；
   命中即替换文案，未命中直接用模板。默认 `allow_online_call=false`，在线**零网络请求**。
3. **防幻觉校验**：禁止新增《作品名》、年份、评分、数字、Markdown / 链接；禁止丢掉全部主题词与
   类别词（防止「合规但空洞」）。任一不通过即回退模板。无密钥 / 超时 / 服务异常同样回退。
4. **证据链不变**：`evidence[]` 完全由算法生成，润色层不读写；`debug.reason_detail.reason_source`
   标注 `template` / `llm_cache` / `llm_live`，便于答辩现场说明来源。

因此启用润色不影响相关性、多样性、发现意愿、耗时四类实验指标，也不影响可复现性。
自定义服务用 `register_polisher(name, fn)` 注册，`fn(base, evidences[, context])` 返回字符串或
`(字符串, 来源标记)`；旧的两参数签名仍兼容。

**服务配置与配额**：项目根 `.env` 由 `config.load_dotenv()` 用标准库解析并注入环境变量，
再经 `apply_llm_env()` 映射到 `reason.llm.*`；优先级为 `默认配置 < .env < --config < --set`。
密钥只存在于 `.env` / 环境变量，不进入 `cfg`、manifest 或任何产物。客户端按 `rpm` 做 60 秒滑动窗口
限流；每次调用读取响应的 `usage.total_tokens`，累计到 `artifacts/llm_usage.json`（当前分钟窗口、
ISO 周、历史累计），触及 `tpm` / `weekly_tokens` 即抛 `LLMUnavailable` 并降级模板。
理由缓存键包含 `data_fingerprint`，A 的真实数据到位后旧缓存自动失效，不会误用合成数据时期的文案。

---

## 5. 参数表

### 数据与分类 `data.* / category.*`

| 参数 | 默认 | 含义 |
|---|---|---|
| `data.path` | `A交付包/A交付包/works.json` | 正式数据源（4000 部真实作品）；换数据只改这里 |
| `data.format` | `auto` | 后缀不符时可强制指定 `csv/json/jsonl/sqlite` |
| `data.strict` | `false` | true 时单条解析失败即中断（默认只记录不中断） |
| `data.derive_series` | `true` | A 未提供 series 时，从标题续集编号 / 副标题保守派生（本次 227 部） |
| `category.same_fields` | `["form","presentation"]` | **同类判定维度**（协作约定核心） |
| `category.cross_require_shared_dimension` | `false` | 跨类是否要求至少共享一个维度（遵循 A 的口径：允许同为动画但形态不同） |
| `category.dimension_separation_check` | `true` | 检测三维混用 |
| 维度判定 | 按取值内容 | `medium` / `category` 等含混列由 `infer_dimension_columns()` 抽样判定，结果写进 `validation_report.json.column_inferences` |

### 文本与向量 `text.* / representation.*`

| 参数 | 默认 | 含义 |
|---|---|---|
| `text.tokenizer` | `english` | 中英混合：中文单字/bigram/trigram + 英文整词与轻量词干；可切 `char_bigram` / `jieba` / `whitespace` |
| `text.field_weights.*` | 见第 2 节表 | 字段加权；结构化题材标签不过停用词 |
| `text.synopsis_keywords` | `12` | 每部作品从简介抽取的关键词数 |
| `text.use_concept_alias` / `concept_boost` | `true` / `1.5` | 中英双语概念词典增强开关与权重（拉丁别名按整词匹配，避免 `war` 命中 `toward`） |
| `repr.backend` | `concept` | 向量后端 |
| `repr.min_df` / `max_df_ratio` | `1` / `0.85` | 词项过滤 |
| `repr.max_features` / `max_postings` | `60000` / `400` | 词表与倒排长度上限（本次实测词表 29072） |
| `repr.expansion_alpha` / `neighbors` / `top_terms` | `0.35` / `4` / `30` | 共现语义扩展强度 |
| `repr.lsa_dim` / `lsa_iterations` / `lsa_seed` | `64` / `24` / `42` | LSA 后端参数 |

### 召回与重排 `recall.* / rerank.*`

| 参数 | 默认 | 含义 |
|---|---|---|
| `recall.candidate_pool` | `100` | 离线为每作品每栏保存的候选数（存整数下标，紧凑 JSON 21 MB） |
| `recall.broad_limit` | `400` | 倒排粗召回上限，控制 4000 部规模下的构建耗时 |
| `recall.per_lane_k` | `5` | 每栏返回条数（与 A 的评测工作簿一致：各最多 5 部） |
| `recall.exclude_duplicate_titles` | `true` | 同名条目去重 |
| `recall.single_signal_penalty` | `0.6` | **单信号校正**：仅一个共享关键词、无题材/概念/主创/系列印证时，相关度乘此系数 |
| `recall.weak_signal_penalty` | `0.85` | 仅共享 2 个关键词、同样无其它印证时的系数 |
| `rerank.exploration` | `0.5` | 默认探索程度 |
| `rerank.lambda_at_zero_exploration` / `..._one_...` | `0.95` / `0.45` | λ 映射区间 |
| `rerank.redundancy_weights.*` | `lsa .35 / genre .25 / keyword .20 / series .10 / people .10` | 冗余度分项权重 |
| `rerank.max_per_series` | `1` | 同系列最多几部 |
| `rerank.max_per_category_cross` | `2` | 跨类栏每个展示类别最多几部 |
| `rerank.enforce_constraints_as_hard_filter` | `false` | 约束改为硬过滤 |

### 推荐理由 `reason.*`（可选增强）

| 参数 | 默认 | 含义 |
|---|---|---|
| `reason.polish_provider` | `none` | `none` 零依赖模板（默认）/ `llm` 内置润色 / 自定义注册名 |
| `reason.allow_online_call` | `false` | 缓存未命中时是否允许实时调用模型；**建议保持 false** |
| `reason.cache_file` | `artifacts/reason_cache.json` | 离线预生成与在线读取共用的理由缓存 |
| `reason.max_evidence` | `4` | 每条理由附带的证据条数上限 |
| `reason.llm.endpoint` / `model` | 默认 OpenAI 兼容端点 / `gpt-4o-mini` | 本项目 `.env` 覆盖为 `models.sjtu.edu.cn/api/v1` / `qwen`；换厂商只改配置或 `--set` |
| `reason.llm.api_key_env` | `RECSYS_LLM_KEY` | 密钥环境变量名，密钥不落盘；`api_key_optional` 供本地无密钥服务 |
| `reason.llm.temperature` / `max_tokens` | `0.3` / `256` | 生成参数 |
| `reason.llm.timeout` / `retries` | `15` / `1` | 超时与重试，失败静默降级 |
| `reason.llm.max_chars` | `120` | 润色结果字数上限（防跑题） |
| `reason.llm.rpm` | `0`（不限） | 每分钟请求数上限，滑动窗口限流；本项目 `.env` 设为 `10` |
| `reason.llm.tpm` / `weekly_tokens` | `0`（不限） | 每分钟 / 每周 token 上限，超限自动降级；`.env` 设为 `300000` / `1000000000` |
| `reason.llm.usage_file` | `artifacts/llm_usage.json` | 用量台账；记录分钟窗口、ISO 周与累计 token |

运行：`python -m recsys polish-reasons --dry-run`（试算）→ `python -m recsys polish-reasons`
（预生成）→ `python -m recsys --set reason.polish_provider=llm recommend --id jw_ts4`（启用）。
真实数据上已用 `qwen` 验证：四种子 × `diverse` × 0.5 档共 40 条模板，7 次请求、34 条润色成功、
6 条被防幻觉校验拦下回退模板；审阅表已随 `B交付包/` 收录。

### 实验 `experiment.*`

| 参数 | 默认 | 含义 |
|---|---|---|
| `seed` | `42` | 分层抽样与盲评随机化的固定种子 |
| `test_size` | `40` | 测试作品数（按类别分层抽样，四个评测种子强制纳入） |
| `seed_work_ids` | 四个 `jw_*` ID | A 工作簿指定的评测种子，**保证人工评测与离线实验用同一批作品** |
| `evaluation_k` | `5` | 交付包 `deliver` 每栏展示数 |
| `blind_trials` | `10` | 盲评组数 |
| `strategies` | `baseline,vector,diverse` | 参与对比的方案 |

---

## 6. 实验设计与指标

对 `test_size` 部测试作品 × 3 方案 × 2 栏分别生成推荐，计算四类指标：

| 维度 | 指标 | 定义 |
|---|---|---|
| 相关性 | `relevance_mean` / `relevance_top3` | 平均内容相关度 / 前 3 条相关度 |
| | `evidence_coverage` | 理由含真实共享特征证据的比例（可追溯性代理） |
| 多样性 | `ild` | 列表内多样性 = 1 − 平均两两冗余度 |
| | `genre_coverage` / `concept_coverage` / `category_coverage` | 覆盖的类型/主题/类别数 |
| | `series_repeat_rate` | 同系列扎堆比例（越低越好） |
| 发现意愿 | `discovery_proxy` | `0.4×类别新颖 + 0.3×主题新颖 + 0.3×内容距离` |
| | `cross_novel_ratio` / `rare_ratio` | 跨类且主题不完全重合比例 / 冷门作品比例 |
| 效率 | `elapsed_ms` | 单次两栏推荐总耗时 |

**用户评测（A 组织、B 设计指标、C 记录反馈）**：`outputs/blind_evaluation.html` 隐藏算法名称、随机化列表顺序，每列表收集相关性/多样性/发现意愿 1–5 分与「此前不了解但愿意尝试」勾选；匿名码映射单独存 `blind_mapping.json`（不给参与者）。CSV 版可做纸质评测。正如任务书要求，报告须**如实说明参与人数与局限**。

**可复现**：`outputs/experiment_manifest.json` 记录种子、测试作品 ID 列表、完整配置、数据指纹、代码版本、指标定义与复现命令；固定这三项即可重跑出完全一致的结果。

### 本次正式运行结果（A 的真实数据，4000 部，40 部测试作品，seed=42，每栏 5 部）

| 方案 | 相关性 | 多样性 ILD | 同系列扎堆 | 发现意愿代理 | 单次双栏耗时 |
|---|---|---|---|---|---|
| 基础相似推荐 | 0.0954 | 0.8841 | 0.0312 | 0.6067 | 1.6 ms |
| 文本向量推荐 | **0.2062** | 0.8123 | 0.0563 | 0.5895 | 1.7 ms |
| 向量 + 多样性重排 | 0.1988 | 0.8401 | **0.0042** | **0.6044** | 45.4 ms |

| 跨类栏 | 相关性 | ILD | 同系列扎堆 | 类别覆盖 |
|---|---|---|---|---|
| 基础相似推荐 | 0.1015 | 0.9047 | 0.0125 | 2.18 |
| 文本向量推荐 | **0.2117** | 0.8294 | 0.0542 | 1.90 |
| 向量 + 多样性重排 | 0.1988 | 0.8614 | **0.0000** | **2.85** |

**结论（数据驱动，不预设方向）**：

1. **语义向量的价值最明确**：相关度 0.0954 → 0.2062（+116%），说明概念词典 + 语料共现扩展
   确实把「措辞不同但主题接近」的作品召回来了；理由可追溯比例三方案均为 1.000。
2. **ILD 要和相关度联合看**：基础方案的 ILD 最高（0.8841），但它的相关度只有 0.0954——
   结果彼此不像、与种子也不像，属于「召回松散」而非「有效多样」。重排方案在保持约 2 倍
   相关度的前提下，ILD 相对纯向量方案 0.8123 → 0.8401（+3.4%）。
3. **重排最直接的收益是抑制扎堆与打开类别**：同系列扎堆 0.0563 → 0.0042（−92.6%），
   跨类栏类别覆盖 1.90 → 2.85（+50%），跨类栏同系列扎堆降到 0。这来自 MMR 冗余惩罚
   与跨类类别配额，而不是简单地把相关度调低（0.2117 → 0.1988，仅 −6.1%）。
4. **发现意愿代理三方案接近**（0.590–0.607），且离线代理受「召回松散」影响天然偏高；
   「此前不了解但愿意尝试」必须由 A 组织的人工盲评给出，工作簿中参与者人数目前为 0。
5. **效率**：MMR 重排把单次双栏耗时从约 1.7 ms 提到 45 ms 量级（含 4000 部候选的在线重排），
   仍在可接受的百毫秒内；候选集已离线预计算，展示时无需等待。若需压到 20 ms 以内，
   可减小 `recall.candidate_pool` 或 `recall.per_lane_k`。

图表、分栏明细、典型案例见 `outputs/experiment_report.html`；已随 `B交付包/experiment/` 收录。
结论只在本次 4000 部快照、40 部测试作品与本次参与者范围内成立，勿外推到全平台。

---

## 7. 运行与复现步骤

```bash
# 完整复现（A 的正式数据，默认配置已指向 A交付包/A交付包/works.json）
python -m recsys validate
python -m recsys build                       # 4000 部约 2–3 分钟
python -m recsys experiment --seed 42 --test-size 40
python -m recsys deliver                     # 生成 B交付包/
python scripts/export_api_samples.py         # 给 C 的固定样例响应

# 其它常用命令
python -m recsys recommend --id jw_ts4 --strategy diverse --exploration 0.8 --k 5
python -m recsys compare   --id jw_tm92641
python -m recsys serve     --port 8000
python -m unittest discover -s tests -v
```

A 若更新数据，只需 `validate` → `build` → `experiment` → `deliver` 四步；
候选集、理由缓存都绑定数据指纹，旧产物自动失效，不会串版。

### 产物清单

| 文件 | 内容 |
|---|---|
| `artifacts/build_manifest.json` | 数据指纹、配置、校验摘要、产物路径 |
| `artifacts/validation_report.json` | 字段覆盖率、类别分布、警告、错误、重复项 |
| `artifacts/works.json` | 规范化后的作品数据（C 可直接读取） |
| `artifacts/neighbors.json` | 两栏候选池（离线预计算） |
| `outputs/recommendations_all.json` | **三种方案的推荐结果**（含理由与证据） |
| `outputs/metrics_*.csv` | 逐作品明细 + 方案汇总 + 分栏汇总 |
| `outputs/experiment_report.html` | **SVG 图表 + 表格 + 典型案例**，可直接截图进 PPT |
| `outputs/blind_evaluation.html/.csv` | 盲评表 |
| `outputs/case_studies.json` | 典型案例原始数据 |
| `outputs/experiment_manifest.json` | 可复现参数清单 |
| `B交付包/evaluation/评测展示.html` | 匿名展示页（12 参与者 × 列表 1/2/3 × 同类/跨类），A 评测现场直接用 |
| `B交付包/evaluation/工作簿辅助列.csv` | 与《用户评测.xlsx》72 行一一对应的 F 展示数 / K 展示 ID / 耗时备注 |
| `B交付包/evaluation/推荐结果_四种子.json` | 四种子 × 三方案 × 两栏的 work_id / score / reason / evidence / 耗时 |
| `B交付包/evaluation/delivery_manifest.json` | 交付参数、种子、工作簿 SHA-256、耗时与复现命令 |
| `data/sample/api_samples.json` | 给 C 的固定样例响应（真实作品 `jw_ts4`，含中文别名搜索验证） |
| `artifacts/reason_cache.json` | 可选：离线预生成的润色理由缓存（不启用则不存在） |
| `artifacts/llm_usage.json` | 可选：请求数与 token 用量台账（分钟窗口 / 每周 / 累计） |
| `outputs/reason_polish_review.csv` | 可选：模板 / 润色 / 校验结果 / 证据的人工复核表 |

---

## 8. 可拓展点与已知局限

**可拓展**（均不需改主流程）：新数据源 `register_source`、新分词器 `register_tokenizer`、新向量后端 `register_backend`、新推荐方案 `register_strategy`（实验框架自动纳入对比）、理由润色 `register_polisher`（内置 `llm` provider 已实现）。图推荐 / 个性化 PageRank 按任务书列为后续拓展，可作为新策略接入。

**与 LLM 的边界**：本期只把「理由文案润色」交给模型，且放在离线、可缓存、可人工复核的位置。
以下内容**有意不接入**：在线实时排序（破坏延迟与可复现）、同类/跨类判定（破坏维度分离与可解释性）、
指标计算与盲评打分（必须确定性）、候选集预计算（成本无收益）。尚未实现但接口已预留的后续拓展：
① 离线作品信息补全（批量抽取主题概念 / 关键词 / 系列 / 情绪基调，回灌 `taxonomy.json` 与数据字段，
   直击下面第 1 条局限）；② `representation.external` 后端作为第四种方案纳入对比；
③ 自然语言兴趣输入解析为 `exploration` 与筛选条件。

**已知局限**（本次真实数据上实际观察到的）：
1. 默认向量后端是「TF-IDF + 中英双语概念词典 + 共现扩展」的稀疏语义近似，不是深度语义模型；
   4000 部平均每个文档 41.9 个词项、命中 1.41 个概念，798 部未命中任何概念，
   这些作品的跨类召回主要依赖题材与关键词，相关度绝对值偏低（0.1–0.2 属稀疏向量常态）。
   装 numpy 后可切 `lsa` 后端对比，或用 `external` / `transformer` 后端替换。
2. 离线指标是「相关性 / 发现意愿」的代理，不能替代用户评测；最终结论必须结合盲评结果并说明参与人数。
   特别地，召回松散的方案会让 ILD 与发现意愿代理虚高，必须和相关度联合解读。
3. 无真实用户评分记录时不做个性化排序；首版用户反馈只记录、不实时更新模型（符合任务书范围控制）。
4. 候选池离线固定，数据或向量后端变化后必须重跑 `build`；`neighbors.json` 带数据指纹校验，
   指纹不匹配会自动回退实时召回，不会返回过期结果。
5. A 的 `keywords` 由词频 × IDF 自动派生，可能含人名或低频形容词语（如 `unrelenting`），
   且存在一词多义（`chemistry` 在 Breaking Bad 指化学、在约会节目指两人火花）。
   已用**单信号校正**缓解：仅一个共享关键词、且无题材/概念/主创/系列印证时相关度 ×0.6
   （`recall.single_signal_penalty`），避免孤证排到首位；词本身仍留在 `evidence[]` 供复核，
   理由文本优先展示中文概念/题材，英文原始词不进中文句子。A 的失败案例页应重点登记这类误推。
6. `series` 为保守派生（仅续集编号 / 冒号副标题且至少两部共享），未覆盖的系列不会被抑制；
   `languages` 全缺、`regions` 缺 82，地区/语言信号有限。
7. 快照来自 JustWatch / IMDb / TMDB 历史数据，有平台与年代偏差；结论不可外推到实时平台。
