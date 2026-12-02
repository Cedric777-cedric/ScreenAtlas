"""Build offline bilingual display resources. No recommendation/data changes."""
from pathlib import Path
import json,re,base64
ROOT=Path(__file__).resolve().parent
PAIRS='''影视探索|Film & TV discovery
匿名推荐体验|Anonymous recommendation study
无需姓名、手机号或登录|No name, phone number or study account required
演示导览|Demo guide
算法实验报告 ↗|Algorithm report ↗
参与盲测 ↗|Blind study ↗
从一部喜欢的作品，|Start with a work you love.
发现下一种可能。|Discover a different possibility.
电影与剧集，真人与动画。沿着共同主题探索，也为陌生的形式留一个位置。|Films and series, live action and animation. Follow shared themes and discover unfamiliar formats.
搜索作品或别名，例如：绝命毒师 / Forrest Gump|Search a title or alias, e.g. Breaking Bad / Forrest Gump
搜索作品|Search works
搜索作品 →|Search works →
盗梦空间|Inception
绝命毒师|Breaking Bad
驯龙高手 2|How to Train Your Dragon 2
降世神通|Avatar: The Last Airbender
按作品形态与表现形式筛选|Filter by format and presentation
作品形态|Format
表现形式|Presentation
全部|All
电影|film
剧集|series
真人电影|live-action film
真人剧集|live-action series
动画电影|animated film
动画剧集|animated series
真人|Live action
动画|Animation
浏览作品|Browse works
类型与主题独立展示；分类按来源标签，含纪录片等边界情况。|Genres and themes are separate. Categories follow source labels, including documentary and other boundary cases.
沿着兴趣，向外探索|Follow your interests. Explore further.
推荐方案|Recommendation method
向量＋多样性重排|Text vectors + diversity reranking
向量 + 多样性重排|Text vectors + diversity reranking
文本向量|Text vectors
基础相似|Basic similarity
探索程度|Exploration
偏重相似 ⟷ 增加多样性|More similar ⟷ More diverse
01 同类佳作|01 Within-category picks
02 跨类发现|02 Across-category discoveries
作品形态与表现形式均相同|Same format and presentation
形式不同，保留可追溯的内容关联|Different category, with traceable content connections
同类推荐|Within-category recommendations
跨类推荐|Across-category recommendations
数据来源与分类口径|Data source and category definitions
历史快照，非当前上架信息。|Historical snapshot; not current availability.
查看原始来源 ↗|View original source ↗
同类依据形态×表现形式；未标记动画的纪录片、综艺等也可能归入真人。已修正已发现的 The Flash 误标。|Categories use format × presentation. Documentaries and variety shows without animation tags may be classed as live action. The identified Flash label error has been corrected.
为什么推荐？查看证据|Why this recommendation? View evidence
来源字段：|Source field: 
查看作品 →|View work →
感兴趣|Interested
不感兴趣|Not interested
已记录|Recorded
兴趣反馈已保存；本版本不实时更新模型。|Feedback saved. This version does not update the model in real time.
暂无符合条件的候选。|No matching candidates available.
正在生成推荐…|Generating recommendations…
正在读取作品与推荐…|Loading work and recommendations…
正在读取作品…|Loading works…
正在搜索…|Searching…
请输入名称或别名。|Please enter a title or alias.
没有匹配结果，可尝试英文原名或取消筛选。|No matches. Try the original title or remove filters.
请求失败|Request failed
年份未知|Year unavailable
地区暂无资料|Region unavailable
暂无简介|Synopsis unavailable
暂无资料|Not available
来源未提供|Not provided by source
暂无|Not available
导演：|Director: 
演员／配音：|Cast / voice cast: 
语言：|Language: 
票| votes
部作品 · 离线推荐 · 无在线模型调用| works · offline recommendations · no live model calls
两栏推荐已生成|Both recommendation lists are ready
本次服务内计算时间|server computation time for this request
下一步|Next
关闭|Close
现场演示|Demo guide
搜索“绝命毒师”，展示别名命中与真实数据来源。|Search for Breaking Bad to demonstrate alias matching and data provenance.
打开作品，说明形态、表现形式与内容类型是三个维度。|Open a work and explain the distinction between format, presentation and genre.
对比“同类佳作”和“跨类发现”，展开一条推荐证据。|Compare the two recommendation lanes and expand the evidence behind a recommendation.
把探索程度从0调到1，观察列表变化；说明相关性与多样性的权衡。|Use How to Train Your Dragon 2: move exploration from 0 to 1 and discuss relevance versus diversity.
切换基础相似／文本向量／多样性方案；不要把内部相关度当成人工准确率。|Compare basic similarity, text vectors and diversity. Internal relevance is not human accuracy.
点击兴趣反馈，随后展示盲测流程与实验报告；未完成20人时如实说明进度。|Record interest, then show the study and report. State the actual participant count.
帮我们发现，|Help us discover
怎样的推荐值得看。|what makes a recommendation worth watching.
你将比较三组推荐，每组含同类与跨类两栏，每栏5部。预计约10–15分钟。列表不展示算法名称，请仅根据内容评价。|Compare three lists. Each has two lanes with five works per lane. Allow about 10–15 minutes. Method names are hidden; judge only the content.
你的起点作品 · |Your starting work · 
你对起点作品／题材的了解程度 |How familiar are you with the starting work or its subject? 
请选择|Please select
看过这部作品，或对它比较熟悉|I have watched this work or know it fairly well
没看过，但喜欢相关题材|I have not watched it, but enjoy similar subjects
作品与题材都不了解|I am unfamiliar with both the work and its subject
我了解上述说明，自愿参加；这是我本人的一次体验。|I understand the information above and voluntarily participate as one individual.
开始比较 →|Start comparing →
请先选择熟悉程度并确认自愿参与。|Select your familiarity and confirm your voluntary participation first.
请阅读两栏全部作品后分别评价|Read all works in both lanes, then rate each lane separately
此前不了解，读完介绍愿意尝试|Previously unfamiliar to me, and I would now like to try it
与喜欢起点作品的原因有多相关？|How relevant is this lane to why you like the starting work?
1完全无关 · 3部分相关 · 5高度相关|1 not relevant · 3 partly relevant · 5 highly relevant
这一栏题材、设定或风格有多少变化？|How varied are the subjects, settings or styles in this lane?
1几乎相同 · 3有一些变化 · 5差异明显|1 almost identical · 3 some variety · 5 clearly varied
可选：误推、重复或理由不合理的地方|Optional: irrelevant picks, repetition or unsupported explanations
返回说明|Back to introduction
上一组|Previous list
确认并提交本次评价|Confirm and submit my ratings
保存并看下一组 →|Save and view the next list →
你的评价已保存。|Your ratings have been saved.
这是流程演练，没有写入正式研究数据。|This is a dry run. No formal research data was stored.
无需再转发文件或重复填写。请告诉邀请你的同学你已完成，谢谢！|No file forwarding or repeat submission is needed. Let your inviter know you have finished. Thank you!
此邀请已完成评价。|This invitation has already been completed.
感谢参与，请勿重复提交。|Thank you. Please do not submit again.
请使用专属邀请链接。|Please use your personal invitation link.
每位参与者有一个独立链接，请向邀请你的同学索取。请勿使用他人的链接。|Each participant has a separate link. Ask your inviter for yours, and do not use another person's link.
邀请链接不存在或已失效|The invitation is missing or invalid
请选择熟悉程度|Please select your familiarity
评分必须为1–5的整数|Ratings must be whole numbers from 1 to 5
需要完成三组、两栏共六份评价|Complete both lanes in all three lists: six ratings in total
发现作品选择不合法|Invalid discovery selection
备注过长|Comment is too long
用时不合法|Invalid duration
无效邀请|Invalid invitation
提交内容过大|Submission is too large
服务暂时不可用，请稍后重试，勿关闭页面|Service temporarily unavailable. Retry shortly and keep this page open
需要管理员导出码|Administrator export code required
盲测记录管理|Study administration
管理员导出码仅供组内保存，勿发给参与者。|Keep the administrator export code within the team. Do not share it with participants.
输入管理员导出码|Administrator export code
查看完成进度|View completion status
下载CSV|Download CSV
导出码错误或服务异常|Incorrect export code or service error
已完成 |Completed 
 人| participants
家庭关系|family relationships
悬疑推理|mystery and deduction
犯罪与正义|crime and justice
战争与和平|war and peace
记忆与梦境|memory and dreams
探险发现|exploration and adventure
超能力|superpowers
剧情|drama
犯罪|crime
惊悚|thriller
科幻|science fiction
动作|action
奇幻|fantasy
喜剧|comedy
家庭|family
音乐|music
恐怖|horror
爱情|romance
纪录片|documentary
历史|history
战争|war
冒险|adventure
西部|western
运动|sport
美国|United States
英国|United Kingdom
日本|Japan
中国|China
韩国|South Korea
法国|France
加拿大|Canada
印度|India
两部作品|both works
年代相近|similar release periods
预计算记录|precomputation record
离线备份候选 · 四个可推荐起点|cached candidate works · four supported starting works
离线备份只预计算四个起点，请选择上方快捷作品；完整4000部请启动Demo服务。|This backup supports four starting works. Use the shortcuts above; start the server for the full 4,000-work catalog.
课程演示 · 4,000 部历史快照 · IMDb / TMDB 评分分别展示，不代表实时口碑。推荐理由来自离线规则与证据，当前未启用在线大模型。无海报的作品使用文字封面，不伪造剧照。|Course demo · 4,000 historical records · IMDb and TMDB scores are separate, not live reviews. Explanations use offline rules and evidence. No live LLM is enabled; text cards replace unavailable artwork.
课程研究使用 · 自愿参与 · 可在提交前退出。我们保存匿名编号、起点作品熟悉程度、评分、选择及提交时间。每个邀请链接仅供一人，最终提交后不再修改；请勿转发给其他参与者或查看其他版本。|Course research · voluntary participation · leave before submitting if you wish. We store an anonymous ID, familiarity, ratings, choices, display language and submission time. Each invitation is for one person. Final submissions cannot be changed; do not share links or inspect other versions.
中文简介为AI辅助译写，仅用于阅读；切换English可查看来源英文。未提供中文译写的条目保留英文原文。|Chinese synopses are AI-assisted renderings for readability. Switch to English for the source text. Untranslated catalog entries retain their original English.
语言选择会被记住；切换语言不会清空已填写的评分。|Your language preference is saved. Switching language preserves your ratings.
'''
def main():
 ui=dict(line.split('|',1) for line in PAIRS.splitlines() if line.strip())
 summaries=json.loads((ROOT/'web/zh_synopses.json').read_text(encoding='utf8'))
 cache=json.loads(re.search(r'const CACHE=(.*?);window.fetch=',(ROOT/'offline_demo.html').read_text(encoding='utf8'),re.S).group(1))
 assert set(summaries)<=set(cache['works']), 'Frozen V1 works must stay in the backup'
 syn={w['synopsis']:summaries[k] for k,w in cache['works'].items() if k in summaries}
 metadata=json.loads((ROOT/'web/display_metadata.json').read_text(encoding='utf8')) if (ROOT/'web/display_metadata.json').exists() else {}
 rows=json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8'))
 catalog_path=ROOT/'web/catalog_zh.json'
 catalog=json.loads(catalog_path.read_text(encoding='utf8')) if catalog_path.exists() else {}
 common_path=ROOT/'web/zh_titles_common.json'
 common=json.loads(common_path.read_text(encoding='utf8')) if common_path.exists() else {}
 for w in rows:
  wid=w['work_id'];c=catalog.get(wid,{})
  m=metadata.setdefault(wid,{})
  if c.get('synopsis_zh'):
   m.update(synopsis_zh=c['synopsis_zh'],synopsis_kind=c.get('translation_kind','machine'))
  if not m.get('title_zh') and c.get('title_zh'):
   name=c['title_zh'];m['title_zh']=name+('（暂译）' if re.search(r'[\u3400-\u9fff]',name) and '暂译' not in name else '')
   m['title_note']='Machine translation, not a verified release title.'
  if wid in summaries:
   m.update(synopsis_zh=summaries[wid],synopsis_kind='reviewed')
   syn[w['synopsis']]=summaries[wid]
  if w['title'] in common:
   m['title_zh']=common[w['title']];m['title_note']='Common Chinese display name; original title retained.'
 corrections=ROOT/'provenance/manual_poster_corrections.json'
 if corrections.exists():
  for wid,fields in json.loads(corrections.read_text(encoding='utf8')).items():metadata.setdefault(wid,{}).update(fields)
 titles=json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8'))
 for wid,name in titles.items():
  m=metadata.setdefault(wid,{});m['title_zh']=name
  m['title_note']='Display title; marked 暂译 when not independently confirmed. Original ID/title retained.'
 for wid,m in metadata.items():
  poster=ROOT/'web/posters'/(wid+'.jpg')
  # Keep the complete local catalog lightweight. Only the 77 frozen demo/study
  # works embed image bytes for self-contained backups and the private Worker.
  m['poster_url']=('/posters/'+wid+'.jpg') if poster.exists() else ''
 metadata={k:v for k,v in metadata.items() if v.get('title_zh') or v.get('poster_url')}
 metadata={wid:{k:v for k,v in m.items() if k in ['title_zh','synopsis_zh','synopsis_kind','title_note','poster_url','poster_source']} for wid,m in metadata.items()}
 title_pairs={w['title']:metadata[k]['title_zh'] for k,w in cache['works'].items() if metadata.get(k,{}).get('title_zh')}
 ui.update({'暂无海报':'No poster available','悬停或点击查看':'Hover or tap for details','海报来源 ↗':'Artwork source ↗','点击海报可固定或收起；按 Esc 关闭':'Tap to pin or close; press Esc to dismiss','查看作品简介与推荐理由':'Show synopsis and recommendation reason','作品信息':'Work details','（暂译）':' (provisional translation)'})
 ui.update({'松开滑块后更新推荐；相邻数值可能得到相同结果。':'Release the slider to update recommendations; nearby values may produce the same results.','当前方案只按相似度排序；切换为“向量＋多样性重排”可调节探索。':'This method ranks by similarity. Select Text vectors + diversity reranking to adjust exploration.','启用可控探索':'Enable exploration control'})
 ui.update({'怎么判断？':'How to rate these lists','同类：电影/剧集、真人/动画两项都相同；跨类：至少一项不同。题材相关性另行评分。':'Within-category: the same film/series format and live-action/animation presentation. Across-category: at least one differs. Rate subject relevance separately.','三组来自不同推荐方案，并非随机抽片，因此可能出现重复作品。请按每栏整体评分；没有看过起点作品也可以参考其简介作答。':'The three lists come from different methods, not random sampling. Some works may repeat. Rate each lane as a whole. You may use the starting synopsis even if you have not watched it.','从喜欢出发 · 看见更多可能':'A SMALL STEP OUTSIDE YOUR WATCHLIST','下一部，换个角度看':'YOUR NEXT DISCOVERY','内容关联＋可控探索（改进版）':'Content connections + exploration (V2)','V1：向量＋多样性重排':'V1: vectors + diversity','V1：文本向量':'V1: text vectors','V1：基础相似':'V1: basic similarity','贴近原作 · 0':'Closer matches · 0','均衡探索 · 50':'Balanced · 50','大胆发现 · 100':'Broader discovery · 100','偏重相似':'Closer matches','增加多样性':'More variety','避开恐怖题材':'Avoid horror','IMDb最低分':'Minimum IMDb rating','不限':'Any','换一批':'Another batch','重置已看与换批记录':'Reset watched and batch history','20人测试结果 ↗':'20-person study results ↗','我的想看':'My watchlist','上一页':'Previous page','下一页':'Next page','中文简介包含机器译文，可切换English核对原文；未核实的中文片名标为暂译。':'Chinese synopses include machine translations. Switch to English for the source. Unverified translated titles are marked provisional.','原文无可用剧情简介':'The source has no usable plot synopsis'})
 data={'version':'catalog-bilingual-discovery-v2-20261127','ui':ui,'synopses':syn,'works':metadata,'titles':title_pairs}
 text='window.SCREEN_L10N='+json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')+';'
 (ROOT/'web/l10n.js').write_text(text,encoding='utf8')
 print('Bilingual resources:',len(ui),'UI phrases,',len(syn),'Chinese synopses; originals retained.')
if __name__=='__main__':main()
