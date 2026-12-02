"""生成合成样例数据（A 同学数据到位前的临时替代）。

刻意仿真真实数据的各种形态：
- 中英混合列名、中文顿号分隔的列表字段、JSON 字符串列表；
- 评分多种写法（8.5 / 8.5/10 / 85%）、年份写成完整日期；
- 少量脏数据：form 写成「动画电影」、内容类型里混入「动画」、缺失评分/简介；
覆盖 真人电影 / 真人剧集 / 动画电影 / 动画剧集 四类，并保证同一主题跨类别分布，
以便两栏推荐与三种方案的差异可被直观看到。

运行：python scripts/make_sample_data.py --n 140
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "sample"

THEMES = [
    {"concept": "人工智能", "words": ["人工智能", "仿生人", "机器意识", "AI", "人造人"],
     "genres": ["科幻", "悬疑", "剧情"],
     "imagery": ["仿生", "硅基", "回声", "觉醒", "零号", "代码", "机械"],
     "scene": ["一座被算法管理的城市", "封闭的研究基地", "近未来的港口", "虚拟档案馆"]},
    {"concept": "身份探索", "words": ["失忆", "身份", "替身", "身世", "自我"],
     "genres": ["悬疑", "剧情", "犯罪"],
     "imagery": ["镜中", "无名", "双面", "倒影", "旧照片", "第七"],
     "scene": ["一座多雨的北方小城", "旧公寓楼", "边境车站", "剧院后台"]},
    {"concept": "时间循环", "words": ["时间旅行", "时间循环", "平行时空", "回到过去", "重生"],
     "genres": ["科幻", "奇幻", "爱情"],
     "imagery": ["时钟", "昨日", "循环", "冬至", "第七天", "回廊"],
     "scene": ["同一天不断重演的小镇", "旧式火车站", "大学宿舍", "海边灯塔"]},
    {"concept": "太空探索", "words": ["星际", "宇宙", "飞船", "外星", "宇航"],
     "genres": ["科幻", "冒险", "剧情"],
     "imagery": ["星海", "轨道", "深空", "引力", "银河", "光年"],
     "scene": ["远离地球的空间站", "殖民舰队", "荒凉的卫星基地", "深空信标"]},
    {"concept": "末日生存", "words": ["末日", "废土", "幸存者", "灾变", "避难所"],
     "genres": ["科幻", "动作", "惊悚"],
     "imagery": ["灰烬", "余烬", "荒原", "最后", "隔离", "尘埃"],
     "scene": ["文明崩塌后的都市废墟", "地下避难所", "被沙暴吞没的公路", "废弃医院"]},
    {"concept": "悬疑推理", "words": ["悬疑", "推理", "谜案", "真相", "线索"],
     "genres": ["悬疑", "犯罪", "剧情"],
     "imagery": ["迷雾", "证词", "第七封", "谜面", "无声", "暗巷"],
     "scene": ["连日阴雨的街区", "一栋封闭的别墅", "旧警局档案室", "深夜的便利店"]},
    {"concept": "成长", "words": ["成长", "青春", "校园", "少年", "毕业"],
     "genres": ["剧情", "爱情", "喜剧"],
     "imagery": ["夏日", "蝉鸣", "十七岁", "操场", "纸条", "单车"],
     "scene": ["南方小城的高中", "夏天的补习班", "老街书店", "海边夏令营"]},
    {"concept": "家庭关系", "words": ["家庭", "亲情", "父子", "母女", "代际"],
     "genres": ["剧情", "家庭", "纪录片"],
     "imagery": ["家书", "餐桌", "归途", "旧屋", "团圆", "父亲的"],
     "scene": ["三代同住的老房子", "春节前的车站", "乡间老宅", "城市出租屋"]},
    {"concept": "超能力", "words": ["超能力", "异能", "魔法", "觉醒", "咒术"],
     "genres": ["奇幻", "动作", "冒险"],
     "imagery": ["觉醒", "焰", "符文", "血脉", "异瞳", "星痕"],
     "scene": ["隐藏在都市里的学院", "被结界隔开的街区", "古老神社", "异能管理局"]},
    {"concept": "异世界", "words": ["异世界", "转生", "魔法世界", "幻想大陆", "副本"],
     "genres": ["奇幻", "冒险", "喜剧"],
     "imagery": ["异界", "迷宫", "龙与", "契约", "传送", "王国"],
     "scene": ["剑与魔法的大陆", "浮空城邦", "迷宫深处", "边境村庄"]},
    {"concept": "战争与和平", "words": ["战争", "战场", "士兵", "反战", "抵抗"],
     "genres": ["战争", "历史", "剧情"],
     "imagery": ["硝烟", "长夜", "家书", "防线", "无声", "归队"],
     "scene": ["被围困的边境小城", "战时医院", "雪线阵地", "战后小镇"]},
    {"concept": "治愈日常", "words": ["治愈", "日常", "慢生活", "美食", "小镇"],
     "genres": ["剧情", "喜剧", "纪录片"],
     "imagery": ["面包店", "山茶", "午后", "温泉", "猫与", "小森林"],
     "scene": ["靠海的小镇", "山间民宿", "街角咖啡馆", "旧书店"]},
    {"concept": "赛博朋克", "words": ["赛博朋克", "义体", "黑客", "霓虹", "反乌托邦"],
     "genres": ["科幻", "犯罪", "动作"],
     "imagery": ["霓虹", "义体", "雨夜", "数据", "黑市", "编号"],
     "scene": ["巨型企业统治的都市", "地下黑市", "数据监狱", "霓虹街区"]},
    {"concept": "犯罪与正义", "words": ["犯罪", "警察", "卧底", "审判", "司法"],
     "genres": ["犯罪", "悬疑", "剧情"],
     "imagery": ["暗线", "证词", "追缉", "黑白", "庭上", "编号"],
     "scene": ["港口城市的警局", "法庭", "旧案档案室", "雨夜街头"]},
    {"concept": "历史权谋", "words": ["权谋", "宫廷", "王朝", "谋士", "政变"],
     "genres": ["历史", "剧情", "武侠"],
     "imagery": ["长安", "宫阙", "棋局", "诏书", "孤臣", "旧朝"],
     "scene": ["王朝末年的都城", "边关军帐", "深宫", "江南书院"]},
    {"concept": "竞技与热血", "words": ["竞技", "比赛", "冠军", "训练", "热血"],
     "genres": ["动作", "剧情", "纪录片"],
     "imagery": ["终场", "跑道", "最后一球", "加时", "擂台", "队旗"],
     "scene": ["县立体育馆", "职业联赛赛场", "旧训练馆", "校队宿舍"]},
]

PREFIX = ["", "深夜", "遥远", "失落的", "最后的", "无声", "蓝色", "第七", "逆光", "漫长",
          "隐形", "北方", "雨天", "未寄出的", "玻璃", "旧年", "薄暮", "第二次", "静默", "南风"]
SUFFIX = ["", "之诗", "纪事", "手记", "物语", "回声", "边界", "来信", "之夜", "序曲",
          "计划", "档案", "手稿", "旅人", "季节", "附注", "剪影", "航线", "标本", "清单"]
PLOTS = [
    "一名年轻的研究员在一次意外后开始怀疑自己所处的世界",
    "失去部分记忆的主角循着零碎线索回到旧地",
    "两个原本陌生的人因一桩旧案被卷入同一场调查",
    "一支小队奉命前往禁区，却发现任务说明被刻意改写",
    "返乡的主人公在整理遗物时翻出一封没有寄出的信",
    "一群少年在最后一个暑假里决定完成一件没人相信的事",
    "一位退役的调查员接到一通来自二十年前的电话",
    "普通职员在某天下班后走进了一条本不存在的街道",
    "独自守着旧店铺的老人收下了一件不属于这个年代的包裹",
    "转学生在新班级里发现所有人都记得一个不存在的同学",
    "负责夜间巡检的技术员反复在同一层楼听见自己的脚步声",
    "一位纪录片导演回乡拍摄，却拍到了被全村刻意回避的那间屋子",
    "值夜班的护士发现病历上的签名与自己的笔迹完全一致",
    "少年在祖父留下的收音机里听见了尚未发生的天气预报",
    "被调往边远站点的职员，发现前任留下的值班日志写到了三年后",
    "一对多年未联系的兄妹因一纸遗嘱被迫共同踏上旅程",
    "城市里所有钟表在同一分钟停摆，只有一个人记得多出的那一分钟",
    "实习记者整理旧剪报时，认出照片角落里站着现在的自己",
    "剧团排演一出新戏，剧本却逐字记录着演员们尚未说出口的对话",
    "深潜员在海底发现了本应位于内陆的一座火车站",
    "退休教师收到学生寄来的空白明信片，邮戳日期是三十年前",
    "靠替人保管钥匙为生的姑娘，某天打开了一扇没有门的柜子",
    "货车司机在一条废弃公路上连续三次遇见同一个搭车人",
    "小镇上的旧电影院每晚只放一部片子，观众却从不重复",
    "语言学家被请去翻译一批无人能读的手稿，内容是关于她自己的童年",
    "少年们组建的社团只有一条规矩：不许记录任何活动",
    "一支业余登山队在营地捡到写着全员名字的名单，日期是下周",
]
TWISTS = ["一封被涂改的记录", "一段反复出现的梦", "一次无法解释的重逢",
          "一份缺失的档案", "一句被删掉的证词", "一座突然出现的建筑",
          "一张没有背影的合影", "一个被反复划掉的日期", "一段倒着播放的录音",
          "一串查不到归属的编号", "一本写满批注的空白笔记本"]
ENDINGS = ["必须重新定义自己与他人的关系", "选择把真相留在原地",
           "终于理解那场离别真正的含义", "决定向未知再走一步",
           "在两种生活之间做出取舍", "把那段记录重新封存",
           "学会与不确定共处", "第一次主动说出了自己的名字"]

DIRECTORS = ["林见微", "陈屿", "周砚", "苏黎", "高桥澈", "朴允书", "艾伦·费舍",
             "沈知远", "唐栖", "伊藤凛", "玛雅·科尔", "许望"]
ACTORS = ["白榆", "宋原", "陆霜", "何遇", "叶棠", "程野", "江黎", "秦昭",
          "小野葵", "金敏荷", "赵一川", "顾南"]
REGIONS = ["中国大陆", "日本", "美国", "韩国", "英国", "欧洲", "中国香港"]
SOURCES = [("豆瓣", "douban"), ("IMDb", "imdb"), ("TMDB", "tmdb")]

COLUMNS = ["作品ID", "名称", "别名", "作品形态", "表现形式", "内容类型", "简介",
           "关键词", "年份", "地区", "语言", "导演", "编剧", "主演", "来源评分",
           "评分人数", "来源名称", "来源ID", "链接", "获取时间", "系列", "时长", "海报"]


def make_row(i: int, rng: random.Random, dirty: bool,
             used_titles: set[str]) -> dict[str, str]:
    # 每连续 4 部共享同一主题、分别落在 4 个类别里：
    # 这样「同类」与「跨类」两栏都能找到真正有关联的作品，便于演示与实验。
    theme_index = (i // 4) % len(THEMES)
    theme = THEMES[theme_index]
    second = THEMES[(theme_index + 5) % len(THEMES)]
    form = ["电影", "电影", "剧集", "剧集"][i % 4]
    presentation = ["真人", "动画", "真人", "动画"][i % 4]

    for _ in range(40):
        title = (rng.choice(PREFIX) + rng.choice(theme["imagery"]) + rng.choice(SUFFIX)).strip()
        if len(title) >= 3 and title not in used_titles:
            break
    else:
        title = rng.choice(theme["imagery"]) + rng.choice(SUFFIX) + f"·{i}"
    used_titles.add(title)

    w1, w2 = rng.sample(theme["words"], 2)
    rest = [x for x in theme["words"] if x not in (w1, w2)] or theme["words"]
    w3 = rng.choice(second["words"]) if rng.random() < 0.25 else rng.choice(rest)
    plot, scene, twist, ending = (rng.choice(PLOTS), rng.choice(theme["scene"]),
                                  rng.choice(TWISTS), rng.choice(ENDINGS))
    structures = [
        f"《{title}》讲述{plot}。故事发生在{scene}，{w1}与{twist}不断交织；"
        f"随着线索推进，{w2}和{w3}之间的界限逐渐模糊，主角{ending}。",
        f"在{scene}，{plot}。{w1}最初只像一个无关紧要的细节，直到{twist}出现，"
        f"{w2}才与{w3}被联系到一起。最终，主角{ending}。",
        f"{plot}——这是《{title}》的开场。{scene}里，{twist}让众人对{w1}的判断被推翻；"
        f"{w2}与{w3}互为镜像，主角{ending}。",
        f"《{title}》把镜头对准{scene}：{plot}。围绕{w1}的争论、关于{w2}的旧闻，"
        f"以及{w3}留下的一处痕迹彼此呼应。{ending}，成为故事的落点。",
        f"{scene}的平静被{plot}打破。有人把{w1}记进了笔记，也有人坚持那只是{twist}；"
        f"当{w2}与{w3}同时指向同一个名字时，主角{ending}。",
    ]
    synopsis = rng.choice(structures)
    genres = list(dict.fromkeys(theme["genres"][:2]
                                + [rng.choice(theme["genres"] + second["genres"])]))
    keywords = list(dict.fromkeys([w1, w2, w3, theme["concept"]]))
    year = rng.randint(1998, 2025)
    src_name, src_key = SOURCES[i % len(SOURCES)]
    score = round(rng.uniform(5.8, 9.3), 1)
    score_repr = f"{score}" if i % 5 else f"{score}/10"
    if i % 17 == 0:
        score_repr = f"{int(score * 10)}%"  # 百分制写法
    series = ""
    if i % 9 == 0:
        series = f"{theme['imagery']}系列"  # 同系列扎堆，用于验证重排抑制
    elif i % 9 == 1:
        series = f"{theme['imagery']}系列"

    row = {
        "作品ID": f"S{i:04d}",
        "名称": title,
        "别名": "、".join([f"{title}（{rng.choice(['国际版', '剧场版', '原名'])}）",
                          f"{title} {rng.choice(['Original', 'Episode Zero', 'The Beginning'])}"]),
        "作品形态": form,
        "表现形式": presentation,
        "内容类型": "、".join(genres),
        "简介": synopsis,
        "关键词": "、".join(keywords),
        "年份": f"{year}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}" if i % 4 == 0 else str(year),
        "地区": rng.choice(REGIONS),
        "语言": rng.choice(["汉语普通话", "日语", "英语", "韩语"]),
        "导演": rng.choice(DIRECTORS),
        "编剧": "、".join(rng.sample(DIRECTORS, 2)),
        "主演": "、".join(rng.sample(ACTORS, 3)),
        "来源评分": score_repr,
        "评分人数": f"{rng.randint(2, 90)}.{rng.randint(0, 9)}万" if i % 3 == 0
                     else str(rng.randint(500, 900000)),
        "来源名称": src_name,
        "来源ID": f"{src_key}_{10000 + i}",
        "链接": f"https://example.org/{src_key}/{10000 + i}",
        "获取时间": f"2026-11-{rng.randint(10, 22):02d}",
        "系列": series,
        "时长": (f"{rng.randint(88, 165)}分钟" if form == "电影"
                 else f"{rng.randint(6, 24)}集"),
        "海报": "",
    }

    # 少量脏数据：验证字段归一与维度分离
    if dirty and i % 23 == 5:
        row["作品形态"] = "动画电影"          # 混合值
        row["表现形式"] = ""
        row["内容类型"] = "、".join(genres + ["动画"])  # 维度混用
    if dirty and i % 23 == 11:
        row["简介"] = ""                      # 缺失简介
        row["来源评分"] = ""
        row["评分人数"] = ""
        row["表现形式"] = ""
    if dirty and i % 31 == 7:
        row["关键词"] = json.dumps(keywords, ensure_ascii=False)  # JSON 字符串列表
        row["年份"] = ""
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description="生成合成样例数据")
    ap.add_argument("--n", type=int, default=140, help="作品数量")
    ap.add_argument("--seed", type=int, default=20261122)
    ap.add_argument("--no-dirty", action="store_true", help="不生成脏数据")
    ap.add_argument("--out", type=str, default="")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    OUT.mkdir(parents=True, exist_ok=True)
    used_titles: set[str] = set()
    rows = [make_row(i, rng, not args.no_dirty, used_titles) for i in range(args.n)]
    csv_path = Path(args.out) if args.out else OUT / "works.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    json_path = csv_path.with_suffix(".json")
    with json_path.open("w", encoding="utf-8") as f:
        json.dump({"works": rows}, f, ensure_ascii=False, indent=2)
    print(f"已生成 {len(rows)} 部合成作品:")
    print(f"  CSV : {csv_path}")
    print(f"  JSON: {json_path}")


if __name__ == "__main__":
    main()
