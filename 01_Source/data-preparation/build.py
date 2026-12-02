"""Python 3.9+. Run python build.py [source.zip] in any directory."""
import ast
import csv
import hashlib
import io
import json
import math
import re
import sys
import unicodedata
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAGE = "https://www.kaggle.com/datasets/victorsoeiro/netflix-tv-shows-and-movies"
API = "https://www.kaggle.com/api/v1/datasets/download/victorsoeiro/netflix-tv-shows-and-movies"
HASH = "f1463cbfb3c6ed79bbbe86e89fbc508c6e0417a53ddb10822b229fe41dea94b3"
ALIASES = {"tt0075314":"出租车司机","tt0903747":"绝命毒师","tt4574334":"怪奇物语",
           "tt0460649":"老爸老妈的浪漫史","tt0386676":"办公室（美版）","tt2861424":"瑞克和莫蒂",
           "tt0126029":"怪物史瑞克","tt0317219":"赛车总动员","tt0120363":"玩具总动员2",
           "tt0093191":"柏林苍穹下","tt0417299":"降世神通：最后的气宗","tt0120815":"拯救大兵瑞恩",
           "tt0133093":"黑客帝国","tt0109830":"阿甘正传","tt0088763":"回到未来","tt0102926":"沉默的羔羊",
           "tt3398228":"马男波杰克","tt0388629":"海贼王","tt0877057":"死亡笔记","tt0266543":"海底总动员",
           "tt0892769":"驯龙高手","tt0245429":"千与千寻","tt0129167":"铁巨人","tt0372784":"蝙蝠侠：侠影之谜"}

def clean(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").split())

def items(value):
    return list(dict.fromkeys(clean(v) for v in ast.literal_eval(value or "[]") if clean(v)))

def number(value):
    return float(value) if value else None

def save(name, value):
    (ROOT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

def read_csv(archive, name):
    with archive.open(name) as f:
        return list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline="")))

def build():
    archive_path = Path(sys.argv[1]) if len(sys.argv)>1 else ROOT / "source.zip"
    if not archive_path.exists():
        urllib.request.urlretrieve(API, archive_path)
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if digest != HASH:
        raise ValueError("快照版本变化，请核对字段与分类后再更新哈希。")
    retrieved = datetime.fromtimestamp(archive_path.stat().st_mtime, timezone.utc).isoformat()
    with zipfile.ZipFile(archive_path) as archive:
        titles = read_csv(archive, "titles.csv")
        credits = read_csv(archive, "credits.csv")
    people = defaultdict(lambda: defaultdict(list))
    for c in credits:
        names = people[c["id"]][c["role"]]
        name = clean(c["name"])
        if name and name not in names:
            names.append(name)
    seen, imdb_seen = set(), set()
    skips, groups = Counter(), defaultdict(list)
    for r in titles:
        key, imdb, title = r["id"], r["imdb_id"], clean(r["title"])
        genres, desc = items(r["genres"]), clean(r["description"])
        if key in seen or (imdb and imdb in imdb_seen):
            skips["重复来源ID或IMDb ID"] += 1
            continue
        if not all([key,title,genres,desc,r["release_year"]]) or r["type"] not in ("MOVIE","SHOW"):
            skips["缺少核心字段或形态未知"] += 1
            continue
        if not re.fullmatch(r"tt\d+", imdb) or not r["imdb_score"] or not r["imdb_votes"]:
            skips["无可核验的IMDb条目、评分或票数"] += 1
            continue
        form = "电影" if r["type"]=="MOVIE" else "剧集"
        medium = "动画" if "animation" in genres else "真人"
        category = medium + form
        names = people[key]
        groups[category].append(dict(work_id="jw_"+key, title=title, aliases=[ALIASES[imdb]] if imdb in ALIASES else [],
            form=form, medium=medium, category=category, synopsis=desc, genres=genres, keywords=[],
            year=int(r["release_year"]), regions=items(r["production_countries"]), languages=[],
            directors=names["DIRECTOR"], cast=names["ACTOR"][:5], imdb_id=imdb, imdb_score=number(r["imdb_score"]),
            imdb_votes=int(float(r["imdb_votes"])), tmdb_score=number(r["tmdb_score"]), source_id=key,
            source_name="JustWatch / Victor Soeiro", source_url=PAGE, detail_url="https://www.imdb.com/title/"+imdb+"/",
            retrieved_at=retrieved))
        seen.add(key)
        imdb_seen.add(imdb)
    # Round-robin selection protects smaller categories. IDs break vote-count ties.
    for rows in groups.values():
        rows.sort(key=lambda v: (-v["imdb_votes"],v["work_id"]))
    catalog = [rows[i] for i in range(max(map(len, groups.values()))) for _,rows in sorted(groups.items()) if i<len(rows)][:4000]
    stop = set("about after again against along already also always among another around away back become becomes been before being between both called comes could does down during each even ever every everyone everything family finds first from gets goes have having helped helps here herself himself home into later life lives living made make makes many more most much must name needs never next only other others over people place sets some soon story such take takes tells than that their them themselves then there these they things this those through time together tries under upon very wants were what when where which while with within without woman world would years young".split())
    tokens = [Counter(t for t in re.findall(r"[a-z]{4,}", w["synopsis"].casefold()) if t not in stop) for w in catalog]
    frequencies = Counter(t for counts in tokens for t in counts)
    for w, counts in zip(catalog, tokens):
        w["keywords"] = sorted(counts, key=lambda t: (-counts[t]*math.log((1+len(catalog))/(1+frequencies[t])), t))[:6]
    sample = [w for cat in sorted(groups) for w in [v for v in catalog if v["category"]==cat][:10]]
    save("works.json", catalog)
    save("sample40.json", sample)
    assert len(set(w["work_id"] for w in catalog))==len(catalog)
    assert len(set(w["imdb_id"] for w in catalog))==len(catalog)
    assert len(sample)==40 and all(w["category"]==w["medium"]+w["form"] for w in catalog)
    stats = dict(raw=len(titles), excluded=dict(skips), eligible=sum(map(len,groups.values())), selected=len(catalog),
                 distribution=dict(Counter(w["category"] for w in catalog)), snapshot_sha256=digest, retrieved_at=retrieved,
                 missing={k:sum(w[k] in (None, "", []) for w in catalog) for k in catalog[0]})
    save("quality.json",stats)
    print(json.dumps(stats,ensure_ascii=False,indent=2))

if __name__=="__main__":
    build()
