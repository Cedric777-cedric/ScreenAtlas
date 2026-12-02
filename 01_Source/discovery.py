"""V2 product ranking. V1 algorithms and frozen study allocations stay intact.

An interpretable, offline heuristic: synopsis motifs + genres + B text vectors,
then MMR within a relevance floor. This is not a pretrained semantic model and
its internal score is not a probability or human accuracy measure.
"""
import json, math, re, time
from pathlib import Path
from recsys.recommend.pipeline import work_card, WorkNotFound
from recsys.representation.backends import similarity

MOTIFS = {
    '梦境与潜意识': r'\b(dreams?|dreaming|subconscious|unconscious|nightmares?)\b',
    '记忆与身份': r'\b(memor(?:y|ies)|amnesia|identity|identities|remember|forgotten)\b',
    '虚拟现实与意识': r'\b(virtual|simulation|simulated|consciousness|alternate reality|parallel universe|mind.bending)\b',
    '毒品与犯罪组织': r'\b(drugs?|meth(?:amphetamine)?|cartels?|traffick(?:ing|ers?)|narcotics|mafia|mobster|gangsters?|cocaine|heroin|laundering)\b',
    '犯罪调查': r'\b(detectives?|investigat(?:ion|or|es?|ing)|forensic|serial killer|police|murder mystery|homicide)\b',
    '复仇与追逃': r'\b(revenge|vengeance|aveng(?:e|ing)|fugitive|manhunt|assassins?)\b',
    '龙与奇幻生物': r'\b(dragons?|toothless|hiccup|mythical creatures?|magical creatures?|berk)\b',
    '魔法与元素能力': r'\b(magic(?:al)?|wizards?|sorcerers?|elemental|bending|airbender|avatar|supernatural powers?|enchanted)\b',
    '英雄与成长冒险': r'\b(heroes|heroic|hero|quest|destiny|chosen one|save the world|journey|adventures?)\b',
    '战争与抵抗': r'\b(wars?|army|armies|soldiers?|rebellion|resistance|invasion|invaders|dictator)\b',
    '伙伴与团队': r'\b(friendship|friends|team|companions|together|bond|allies)\b',
    '时间旅行': r'\b(time.travel|time.loop|time.machine|timeline|timelines)\b',
    '太空与外星文明': r'\b(aliens?|spacecraft|spaceship|astronaut|galaxy|galactic|outer space)\b',
    '机器人与人工智能': r'\b(robots?|androids?|artificial intelligence|cyborgs?)\b',
    '末日与生存': r'\b(apocalypse|apocalyptic|post.apocalyptic|survival|survivors?|zombies?|pandemic)\b',
    '青春与校园': r'\b(teenagers?|high.school|coming.of.age|adolescen|college|classmates)\b',
    '恋爱与亲密关系': r'\b(romance|romantic|fall(?:s|ing)? in love|couple|marriage|wedding|divorce)\b',
    '体育与竞技': r'\b(sports?|athletes?|football|basketball|baseball|boxing|tournament|championship)\b',
    '音乐与舞台': r'\b(music(?:al|ian)?|singers?|singing|bands?|concert|dancing|dancers?)\b',
    '历史与王权': r'\b(kingdom|throne|emperor|dynasty|medieval|royal|princess|prince|kings?|queens?)\b',
    '医疗与疾病': r'\b(hospital|doctors?|surgeon|cancer|terminal|patients?|illness)\b',
    '家庭与亲情': r'\b(family|families|parents?|mother|father|siblings?|brothers?|sisters?)\b',
}
PATTERNS = {key: re.compile(value, re.I) for key, value in MOTIFS.items()}
# Common motifs are useful supporting context, but weak primary evidence.
WEIGHTS = {key: .35 if key in ['家庭与亲情', '伙伴与团队', '医疗与疾病'] else .65 if key == '英雄与成长冒险' else 1.0 for key in MOTIFS}
EN_MOTIFS=dict(zip(MOTIFS,['dreams and the subconscious','memory and identity','virtual reality and consciousness','drugs and organized crime','criminal investigation','revenge and pursuit','dragons and mythical creatures','magic and elemental abilities','heroes and adventure','war and resistance','friendship and teamwork','time travel','space and alien civilizations','robots and AI','apocalypse and survival','youth and school','romance and relationships','sports and competition','music and performance','history and royalty','medicine and illness','family relationships']))


def jac(a, b):
    return len(a & b) / max(1, len(a | b))


class Discovery:
    version = 'discovery-v2-20261127'

    def __init__(self, svc, root):
        self.svc, self.fs = svc, svc.fs
        self.raw = {w['work_id']: w for w in json.loads((Path(root)/'backend/data/works.json').read_text(encoding='utf8'))}
        corrections=Path(root)/'web/display_corrections.json'
        if corrections.exists():
            for wid,change in json.loads(corrections.read_text(encoding='utf8')).items():
                if wid in self.raw:self.raw[wid]['genres']=[g for g in self.raw[wid]['genres'] if g not in change.get('remove_genres',[])]
        self.motifs, self.tokens, self.quality = {}, {}, {}
        for w in self.fs.works:
            raw = self.raw[w.work_id]
            text = raw.get('synopsis', '')
            # A musician's "pop star dreams" are ambitions, not dream infiltration.
            text = re.sub(r'\b(?:pop star|american|lifelong|childhood|wildest|biggest) dreams?\b|\bdream(?:s|ing)? of [^.!?]*|\b(?:girl|boy|man|woman) of (?:his|her|their) dreams\b', '', text, flags=re.I)
            self.motifs[w.work_id] = {key for key, pattern in PATTERNS.items() if pattern.search(text)}
            literal = re.search(r'\b(subconscious|unconscious|lucid|dreaming|sleep|dream world|nightmares?)\b', text, re.I)
            if not literal or (not set(raw['genres']) & {'scifi','horror','fantasy'} and not re.search(r'\b(subconscious|unconscious|lucid|dreaming|sleep)\b', text, re.I)):
                self.motifs[w.work_id].discard('梦境与潜意识')
            self.tokens[w.work_id] = set(re.findall(r'[a-z]{3,}', raw['title'].lower()))-{'the','and','for','with','from'}
            rating = raw.get('imdb_score') or 0
            votes = raw.get('imdb_votes') or 0
            # Shrink tiny samples toward a neutral prior; quality is a tie-breaker.
            self.quality[w.work_id] = ((votes*rating+3000*6.5)/(votes+3000))/10

    def _red(self, a, b):
        x, y = self.raw[a.work_id], self.raw[b.work_id]
        return (.30*max(0, similarity(self.fs.vectors[self.fs.positions[a.work_id]], self.fs.vectors[self.fs.positions[b.work_id]], self.fs.dense))
                + .30*jac(self.motifs[a.work_id], self.motifs[b.work_id])
                + .20*jac(set(x['genres']), set(y['genres']))
                + .20*jac(self.tokens[a.work_id], self.tokens[b.work_id]))

    def recommend(self, wid, exploration=.5, k=5, exclude=(), avoid_horror=False, min_rating=0):
        t = time.perf_counter()
        if wid not in self.fs.positions:
            raise WorkNotFound(wid)
        if not math.isfinite(exploration) or not 0 <= exploration <= 1:
            raise ValueError('探索程度应在0到1之间')
        if not 1 <= k <= 10 or not math.isfinite(min_rating) or not 0 <= min_rating <= 10:
            raise ValueError('推荐数量或评分筛选不合法')
        a = self.fs.by_id[wid]; raw_a = self.raw[wid]; src = self.fs.positions[wid]
        ma = self.motifs[wid]; ga = set(raw_a['genres']); excluded = {x for x in exclude if x in self.fs.positions}|{wid}
        rows = {'same': [], 'cross': []}
        for i, b in enumerate(self.fs.works):
            if b.work_id in excluded:
                continue
            rb = self.raw[b.work_id]; gb = set(rb['genres'])
            if avoid_horror and 'horror' in gb:
                continue
            if min_rating and (rb.get('imdb_score') or 0) < min_rating:
                continue
            shared = ma & self.motifs[b.work_id]
            mind = {'梦境与潜意识','记忆与身份','虚拟现实与意识'}
            related_mind = bool(ma & mind and self.motifs[b.work_id] & mind)
            strong = [x for x in shared if WEIGHTS[x] >= .65]
            genres = ga & gb
            cos = max(0, similarity(self.fs.vectors[src], self.fs.vectors[i], self.fs.dense))
            # Cancer/family alone cannot connect Breaking Bad to a medical sitcom.
            if not strong and not related_mind and (len(genres) < 2 or cos < .035):
                continue
            specificity = sum(WEIGHTS[x] for x in shared)/max(1, sum(WEIGHTS[x] for x in ma))
            if related_mind:
                specificity = max(specificity, .65)
            g = sum(.3 if x in {'drama','comedy','family'} else 1 for x in genres)/max(1, sum(.3 if x in {'drama','comedy','family'} else 1 for x in ga))
            score = .42*specificity + .24*g + .24*min(1, cos/.25) + .10*self.quality[b.work_id]
            if not genres:
                score *= .65
            score *= .5 + .7*self.quality[b.work_id]
            if ('documentation' in gb or 'reality' in gb) and not gb & ga & {'documentation','reality'}:
                score *= .65
            lane = 'same' if self.fs.category_of[wid] == self.fs.category_of[b.work_id] else 'cross'
            rows[lane].append((b, score, cos, sorted(shared, key=lambda x: (-WEIGHTS[x], x))))
        result = {'work_id': wid, 'strategy': 'discovery', 'strategy_label': '内容关联＋可控探索（V2）', 'exploration': exploration, 'lanes': {}, 'notices': [], 'meta': {}}
        for lane, pool in rows.items():
            pool.sort(key=lambda x: (-x[1], x[0].work_id))
            # Relevance floor remains even at maximum exploration; no random filler.
            floor = max(.20, (pool[0][1]*(.64-.25*exploration)) if pool else 1)
            eligible = [x for x in pool if x[1] >= floor][:180]
            selected, items, seen_titles = [], [], set()
            for n in range(k):
                choices = []
                for entry in eligible:
                    b, rel, cos, shared = entry
                    title = re.sub(r'\W+', '', b.title.casefold())
                    if b.work_id in {x[0].work_id for x in selected} or title in seen_titles:
                        continue
                    red = max((self._red(b, x[0]) for x in selected), default=0)
                    novelty = 1-jac(set(self.raw[b.work_id]['genres']), ga)
                    rank_score = (1-.35*exploration)*rel-(.08+.65*exploration)*red+.12*exploration*novelty
                    choices.append((rank_score, entry))
                if not choices:
                    break
                _, entry = max(choices, key=lambda x: (x[0], x[1][0].work_id))
                b, rel, cos, shared = entry
                selected.append(entry); seen_titles.add(re.sub(r'\W+', '', b.title.casefold()))
                shared_genres = sorted(set(a.genres)&set(b.genres))
                focus = shared[:2] or shared_genres[:2]
                reason = '内容关联：'+('、'.join(focus) if focus else '简介文本关联')+'。'
                if lane == 'cross':
                    reason += f'由{a.display_category}拓展到{b.display_category}。'
                if exploration >= .6 and n:
                    reason += '本轮同时减少相近设定扎堆。'
                en_focus=', '.join(EN_MOTIFS[x] for x in shared[:2]) if shared else ', '.join(sorted(set(raw_a['genres']) & set(self.raw[b.work_id]['genres']))[:2])
                reason_en='Content connections: '+(en_focus or 'synopsis similarity')+'.'
                if lane=='cross':
                    category_en=lambda w:('animated ' if w.presentation=='动画' else 'live-action ')+('film' if w.form=='电影' else 'series')
                    reason_en+=f' Explore from a {category_en(a)} to a {category_en(b)}.'
                if exploration >= .6 and n:reason_en+=' This list also reduces clustering around similar settings.'
                evidence = [{'detail': f'两部作品的原始简介命中“{x}”线索（词表匹配，需结合简介判断）', 'source_field': 'synopsis', 'type': 'motif'} for x in shared[:3]]
                evidence += [{'detail': '共同内容类型：'+'、'.join(shared_genres), 'source_field': 'genres', 'type': 'genres'}] if shared_genres else []
                evidence.append({'detail': '推荐综合主题线索、内容类型、文本向量及小权重评分；内部相关分不代表准确率。', 'source_field': 'ranking-v2', 'type': 'method'})
                for ev in evidence:
                    if ev['type']=='motif':
                        motif=next(x for x in shared if '“'+x+'”' in ev['detail']);ev['detail_en']='Both source synopses match cues for '+EN_MOTIFS[motif]+'. This dictionary match needs contextual interpretation.'
                    elif ev['type']=='genres':ev['detail_en']='Shared source genres: '+', '.join(sorted(set(raw_a['genres']) & set(self.raw[b.work_id]['genres'])))
                    else:ev['detail_en']='Combines content cues, genres, text vectors and a small rating tie-breaker. The internal score is not accuracy.'
                items.append({'work_id': b.work_id, 'rank': n+1, 'work': work_card(b, self.fs), 'reason': reason, 'reason_en':reason_en,'evidence': evidence, 'relevance': round(rel, 5), 'category': b.display_category})
            result['lanes'][lane] = {'items': items, 'count': len(items), 'candidate_pool_size': len(eligible), 'matched_candidates': len(pool)}
            if len(items) < k:
                result['notices'].append(f'{"同类" if lane=="same" else "跨类"}栏只有{len(items)}部符合当前条件；可放宽评分或清除已看过滤。')
        result['meta'] = {'backend': 'offline-motifs+genres+text+MMR', 'version': self.version, 'elapsed_ms': round((time.perf_counter()-t)*1000, 2), 'n_works': self.fs.size, 'excluded_count': len(excluded)-1, 'ranking_note': '基于内容线索的启发式推荐；V2尚未经过新一轮人工盲测。'}
        return result
