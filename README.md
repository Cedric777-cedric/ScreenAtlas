# Screen Atlas

**AI3602 Data Mining · Group 16**

从一部喜欢的电影、剧集或动画出发，在 4,000 部作品中寻找下一部想看的作品。Screen Atlas 将同类与跨类推荐并排展示，让你查看每条推荐的依据，并用 0–100 的探索值调整片单。

Start with a film, series, or animated work you love. Screen Atlas searches a 4,000-title catalog and shows same-category and cross-category suggestions side by side. Inspect the evidence behind each pick and adjust exploration from 0 to 100.

## 运行 Demo · Run the demo

下载并解压仓库，或克隆到本地。完整 Demo 需要 Python 3.10+，使用标准库，可离线运行。Windows 用户可以双击 `01_启动完整Demo.cmd`。

Download and extract the repository or clone it. The full demo runs offline using the Python 3.10+ standard library. On Windows, double-click `01_启动完整Demo.cmd`. To start from a terminal, run the following from the repository root.

```sh
cd 01_Source
python server.py --port 8766
```

打开 [本地 Demo / Local demo](http://127.0.0.1:8766)。按 Ctrl+C 停止服务。Press Ctrl+C to stop the server.

**无需 Python · Without Python** — 下载仓库后用浏览器打开根目录中的 `02_打开离线备份.html`，可体验四个固定起点和三档探索值。Open this file locally for a preview with four starting titles and three exploration settings.

## 试一试 · Try it

1. 搜索「绝命毒师」或 “Breaking Bad”，并选中作品。Search for *Breaking Bad* and select it.
2. 比较两栏，展开一条推荐的依据。同类作品在电影或剧集、真人或动画两个维度均与起点相同。Compare the lists and inspect a recommendation. Same-category titles match the starting title on both format and live-action or animated presentation.
3. 将探索值从 0 调到 100，查看新增和保留的作品。Move exploration from 0 to 100 to see which titles enter or stay on the list.

## 方法与评测 · Methods and evaluation

V1 比较结构化属性匹配、文本向量相似度与多样性重排（MMR）。我们对 40 个起点开展离线比较，并邀请 20 位参与者完成 120 条分栏评价。盲测中，同一参与者在同一栏看到的不同方案片单平均有 52.5% 的作品重合。默认展示的 V2 引入内容线索与相关性下限，尚待新一轮用户评测。

V1 compares structured matching, text-vector similarity, and diversity-aware reranking using maximal marginal relevance. We compared 40 starting titles offline and collected 120 list evaluations from 20 participants. Lists shown to the same participant in the same category shared 52.5% of their titles on average across methods. The default V2 demo adds content cues and a minimum relevance threshold. The user study evaluated V1.

## 项目资料 · Explore the repository

- [应用与算法源码 · Application and algorithm](01_Source/)
- [演示步骤 · Demo walkthrough](02_Demo_Materials/)
- [匿名研究数据与实验结果 · Study data and results](03_Evaluation/)
- [数据与素材来源 · Data and media credits](03_Evaluation/数据与素材来源.txt)
- [AI 使用说明 · AI usage notes](04_AI_Usage/)
- [归档验证记录 · Verification records](05_Verification/)

历史目录来自 Netflix / JustWatch 数据快照，逐作品海报来源记录在项目元数据中。The catalog uses a historical Netflix / JustWatch snapshot. Per-title poster credits are recorded in the project metadata. Third-party materials retain their original attribution.
