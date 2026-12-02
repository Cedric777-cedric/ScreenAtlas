(function(){'use strict';
const C=window.SCREEN_L10N||{ui:{},synopses:{}};let lang='zh';try{lang=localStorage.getItem('screen-language')||'zh'}catch{}if(!['zh','en'].includes(lang))lang='zh';
const originals=new WeakMap();const attrs=new WeakMap();let pending=false;
const entries=Object.entries(C.ui).sort((a,b)=>b[0].length-a[0].length);
function translate(s){if(lang==='zh'){let out=C.synopses[s]||s;if(!C.synopses[s]&&/[\u3400-\u9fff]/.test(s))for(const [en,zh]of Object.entries(C.titles||{}))out=out.split('《'+en+'》').join('《'+zh+'》');return out}let out=C.ui[s];if(out!==undefined)return out;
out=s.replace(/找到 (\d+) 部，展示前 (\d+) 部。/,(_,a,b)=>`${a} works found; showing ${b}.`).replace(/找到 (\d+) 个相关结果，点击作品查看推荐。/,(_,n)=>`${n} matches. Choose a work to explore recommendations.`).replace(/列表 (\d+) · /,'List $1 · ').replace(/现场演示 (\d+) \/ (\d+)/,'Demo guide $1 / $2').replace(/匿名编号 (.*?) · 回执 /,'Participant $1 · Receipt ');
out=out.replace(/简介与关键词的文本内容与《(.*?)》接近（相似度 ([\d.]+)），可作为同一兴趣方向下的延伸观看。/,'The synopsis and keywords resemble “$1” (similarity $2); this may extend the same viewing interest.');
if(/^与《/.test(out))out=out.replace(/^与《(.*?)》同属(.*?)，均涉及/,'Like “$1”, this is a $2; both involve ').replace('；年代相近。','; they are from a similar period.');
out=out.replace('两部作品均涉及','Both works involve ').replace('，但推荐作品采用',', while the recommendation is a ').replace('形式。','.').replace('且「',' Also, “').replace('」参与了两部作品。','” worked on both.');
for(const[a,b]of entries)if(/[\u3400-\u9fff]/.test(a))out=out.split(a).join(b);
return out.replaceAll('「','“').replaceAll('」','”').replace('”和“','” and “').replaceAll('。','.').replaceAll('，',', ').replaceAll('；','; ');}
function apply(){pending=false;document.documentElement.lang=lang==='en'?'en':'zh-CN';
for(const el of document.querySelectorAll('[data-title-id]')){const m=C.works?.[el.dataset.titleId]||{};const value=lang==='en'?el.dataset.titleOriginal:(m.title_zh||el.dataset.titleFallback||el.dataset.titleOriginal);if(el.textContent!==value)el.textContent=value}
for(const el of document.querySelectorAll('[data-synopsis-id]')){const original=el.dataset.synopsisOriginal||'';const value=lang==='en'?original:(C.works?.[el.dataset.synopsisId]?.synopsis_zh||C.synopses[original]||original);if(el.textContent!==value)el.textContent=value}
for(const o of document.querySelectorAll('option:not([value])'))o.setAttribute('value',o.textContent);
const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,{acceptNode(n){return n.parentElement?.closest('script,style,#language-control,textarea,input,[data-no-translate]')?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT}});
let n;while(n=walker.nextNode()){let old=originals.get(n);if(!old||n.data!==old.last)old={source:n.data,last:n.data};let next=translate(old.source);if(next!==n.data)n.data=next;old.last=next;originals.set(n,old)}
for(const el of document.querySelectorAll('[placeholder],[aria-label],[title]')){let saved=attrs.get(el)||{};for(const a of ['placeholder','aria-label','title'])if(el.hasAttribute(a)){let v=saved[a];if(!v||el.getAttribute(a)!==v.last)v={source:el.getAttribute(a)};v.last=translate(v.source);if(el.getAttribute(a)!==v.last)el.setAttribute(a,v.last);saved[a]=v}attrs.set(el,saved)}
document.title=lang==='en'?'Screen Atlas · Film & TV Discovery':'Screen Atlas · 影视探索';const select=document.querySelector('#language-select');if(select)select.value=lang;
}
function schedule(){if(!pending){pending=true;queueMicrotask(apply)}}
function init(){const control=document.createElement('label');control.id='language-control';control.style.cssText='display:inline-flex;align-items:center;gap:7px;white-space:nowrap';control.innerHTML='<span aria-hidden="true">◎</span><select id="language-select" aria-label="Language / 语言"><option value="zh">中文</option><option value="en">English</option></select>';(document.querySelector('header nav')||document.querySelector('header')||document.body).append(control);control.querySelector('select').addEventListener('change',e=>{lang=e.target.value;try{localStorage.setItem('screen-language',lang)}catch{}apply();document.dispatchEvent(new CustomEvent('screen-language-change',{detail:lang}))});new MutationObserver(schedule).observe(document.body,{subtree:true,childList:true,characterData:true});apply()}
window.ScreenI18n={get language(){return lang},translate,apply};if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
