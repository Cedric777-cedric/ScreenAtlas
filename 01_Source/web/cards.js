(function(){
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const meta=w=>(window.SCREEN_L10N?.works||{})[w.work_id]||{};
function title(w){const m=meta(w);return `<span data-title-id="${esc(w.work_id)}" data-title-original="${esc(w.title)}" data-title-fallback="${esc((w.aliases||[]).find(t=>/[\u3400-\u9fff]/.test(t))||'')}" data-no-translate>${esc(window.ScreenI18n?.language==='en'?w.title:(m.title_zh||w.aliases?.[0]||w.title))}</span>`}
function original(w){return `<span data-no-translate>${esc(w.title)}</span>`}
function poster(w){
const m=meta(w),src=m.poster_url||'';return `<div class="poster-card"><div class="poster-art"><span class="poster-fallback" aria-hidden="${src?'true':'false'}"><span class="glyph">◈</span>${title(w)}<small>暂无海报</small></span>${src?`<img src="${esc(src)}" alt="${esc(m.title_zh||w.title)}" loading="lazy" decoding="async" referrerpolicy="no-referrer">`:''}</div>${m.poster_source?`<a class="poster-source" href="${esc(m.poster_source)}" target="_blank" rel="noopener noreferrer">海报来源 ↗</a>`:''}</div>`}
document.addEventListener('error',e=>{if(e.target.matches?.('.poster-art img')){e.target.parentElement.querySelector('.poster-fallback')?.setAttribute('aria-hidden','false');e.target.remove()}},{capture:true});
function synopsis(w){return window.ScreenI18n?.language==='en'?(w.synopsis||w.synopsis_short||''):(meta(w).synopsis_zh||window.SCREEN_L10N?.synopses?.[w.synopsis]||w.synopsis||w.synopsis_short||'')}
function translationNote(w){const m=meta(w);return window.ScreenI18n?.language==='en'?'Original source text. Chinese translations may contain errors.':(m.synopsis_kind==='machine'?'简介为机器翻译；可切换English核对原文。':'中文简介为辅助译写；英文原文可切换查看。')}
window.ScreenCards={title,original,poster,synopsis,translationNote};
})();
