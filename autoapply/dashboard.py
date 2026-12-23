"""One page for working the apply queue.

Written into applications/ and opened from disk, not published: the whole
point is the tailored PDF and the letter sitting next to it, and those are
local files. A hosted page would show the text and lose the resume.
"""

from __future__ import annotations

import base64
import html
import json
import re
from datetime import datetime
from pathlib import Path
from typing import List
from urllib.parse import quote

from .changesview import changes_html

# The tab icon: a dark briefcase on yellow, drawn on a 32-unit grid with thick
# shapes so it still reads at 16px. Yellow because the job boards open beside
# it are mostly white glyphs on blue or violet. Inline, because the page is opened from
# disk and has no server to fetch an icon from.
ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="7" fill="#facc15"/>'
    '<path d="M11 13V6.5h10V13" fill="none" stroke="#1c1917" stroke-width="2.5" '
    'stroke-linejoin="round"/>'
    '<rect x="4" y="12" width="24" height="15" rx="3" fill="#1c1917"/>'
    '<path d="M4 19h24" stroke="#facc15" stroke-width="2"/>'
    '<rect x="13" y="17" width="6" height="5" rx="1" fill="#facc15"/>'
    '</svg>')
ICON_HREF = "data:image/svg+xml," + quote(ICON_SVG, safe=" =:/'")

CSS = """
:root{
  --bg:#0b0d12; --panel:#0f131b; --head:#121722; --sunken:#0b0e14;
  --line:#2a3242; --line-soft:#1d2431;
  --fg:#eef1f6; --fg-soft:#d5dbe6; --fg-mid:#b9c2d1; --fg-dim:#9aa4b6;
  --accent:#a9bcff; --ok:#6fdcb5; --warn:#f0c866;
  --r:12px; --r-sm:8px;
  --sans:ui-sans-serif,-apple-system,"Segoe UI",system-ui,sans-serif;
  --mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,monospace;
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%}
body{background:var(--bg);color:var(--fg);
  font:15px/1.55 var(--sans);-webkit-font-smoothing:antialiased;
  display:grid;grid-template-columns:384px minmax(0,1fr);overflow:hidden}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
button{font:inherit;color:inherit;cursor:pointer;background:none;border:0;text-align:left}
:focus-visible{outline:2px solid #8aa4ff;outline-offset:-2px}
code{font:13px/1.5 var(--mono);background:var(--head);padding:1px 6px;border-radius:5px;
  color:var(--fg-soft)}

/* ---------- sidebar ---------- */
#list{background:var(--panel);border-right:1px solid var(--line-soft);min-width:0;
  display:flex;flex-direction:column;min-height:0}
.shead{padding:22px 20px 16px;flex:none}
.count{display:flex;align-items:baseline;justify-content:space-between;gap:12px}
.count strong{font-size:20px;font-weight:650;letter-spacing:-.01em}
.count span{font-size:13px;color:var(--fg-dim)}
.count b{font-weight:inherit;font-variant-numeric:tabular-nums}
.ctrls{display:flex;gap:8px;margin-top:14px}
.search,#sort{height:42px;border:1px solid #2b3445;border-radius:var(--r-sm);
  background:var(--sunken);color:var(--fg);font:14px var(--sans);padding:0 12px}
.search{flex:1;min-width:0}
.search::placeholder,textarea::placeholder{color:#7f899b}
#sort{flex:none;color:var(--fg-soft);padding:0 8px}

#rows{flex:1;overflow-y:auto;overscroll-behavior:contain;min-height:0;
  border-top:1px solid var(--line-soft)}
#rows,#pane{scrollbar-color:#2f394c transparent;scrollbar-width:thin}
/* a level, folded to one line until it is opened */
.ghead{position:sticky;top:0;z-index:2;width:100%;min-height:44px;padding:0 20px;
  display:flex;align-items:center;justify-content:space-between;gap:12px;
  background:var(--head);border-bottom:1px solid var(--line-soft);
  font-size:14px;font-weight:650;color:var(--fg-soft)}
.ghead:hover,.x:hover{background:#171c27;color:var(--fg)}
.ghead .n{font-size:13px;font-weight:400;color:var(--fg-dim)}
.ghead .g{display:flex;align-items:center;gap:10px}
.ghead .g:before{content:"";width:7px;height:7px;flex:none;margin-left:1px;
  border:solid currentColor;border-width:0 2px 2px 0;transform:rotate(-45deg)}
/* an open level has to stand out from the rows above and below it */
.ghead.open{background:#2d3957;color:#fff;font-size:15px;border-bottom-color:#2d3957}
.ghead.open:hover{background:#354366}
.ghead.open .g:before{transform:translateY(-2px) rotate(45deg)}
.ghead.open .n{color:#c9d3ea}
.item+.ghead{margin-top:14px;border-top:1px solid var(--line-soft)}
.ghead.fix,.ghead.fix.open{color:var(--warn)}
.ghead.sent{margin-top:20px;border-top:1px solid var(--line-soft)}

.item{display:block;width:100%;padding:10px 20px 11px;border-bottom:1px solid #1a202c}
.item:hover{background:#151a25}
.item.on{background:#192136;box-shadow:inset 3px 0 var(--accent)}
.item>span{display:flex;justify-content:space-between;gap:12px}
.item i{font-style:normal;flex:none;font-size:13px;line-height:23px}
.item .ti{font-weight:600}
.item .co{font-size:13px;color:#a3adbe}
.item .co i{line-height:inherit;font-variant-numeric:tabular-nums}
.item .ti b,.item .co b{font-weight:inherit;min-width:0;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.item.on .co{color:var(--fg-soft)}
.item .why{display:block;color:var(--warn);font-size:13px}
.item.done .ti{font-weight:500;color:#c3cbd8}
.item.done .ti i{color:#a3adbe;font-weight:400}
.good{color:var(--ok)}.far{color:var(--fg-soft)}.poor{color:#a3adbe}
.none{padding:26px 20px;text-align:center;color:var(--fg-dim);font-size:14px}

/* the lists that are not tailored roles */
.xs{flex:none;border-top:1px solid var(--line)}
.x{display:flex;align-items:center;justify-content:space-between;width:100%;
  min-height:42px;padding:0 20px;font-size:14px;font-weight:550;color:var(--fg-soft)}
.x+.x{border-top:1px solid #1a202c}
.x.on{background:#1c2438;color:var(--fg)}
.x .n{font-size:13px;font-weight:400;color:var(--fg-dim)}

/* ---------- the role ---------- */
#pane{overflow-y:auto;min-width:0}
.phead{position:sticky;top:0;z-index:5;background:var(--bg);padding:30px 48px 18px}
.ptop{max-width:900px;display:flex;flex-wrap:wrap;gap:16px 32px;
  align-items:flex-start;justify-content:space-between}
.ptop>div:first-child{flex:1 1 360px;min-width:0}
.co2{font-size:16px;color:var(--fg-mid)}
#pane h1{font-size:30px;line-height:1.2;font-weight:680;letter-spacing:-.018em;
  text-wrap:balance;margin-top:4px}
.sub{color:var(--fg-mid);margin-top:6px}
.pacts{display:flex;gap:10px;flex:none}
.btn{height:44px;padding:0 18px;border-radius:var(--r-sm);font-weight:600;
  display:inline-flex;align-items:center;white-space:nowrap;
  border:1px solid #3a465c;background:var(--head)}
.btn:hover{background:#1b2230;text-decoration:none}
.btn.pri{background:var(--accent);border-color:var(--accent);color:#0d1430;font-weight:650}
.btn.pri:hover{background:#c3d0ff}
.btn.done{color:var(--ok);border-color:#2f5a4d}
.pbody{padding:0 48px 64px}
.pbody>*{max-width:900px}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
  border:solid var(--line);border-width:1px 0}
.facts div{padding:13px 16px 14px 0}
.facts span{display:block;font-size:13px;color:var(--fg-dim)}
.facts b{display:block;font-size:18px;font-weight:650;line-height:1.45}
.bar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;
  gap:0 20px;margin-top:22px;border-bottom:1px solid var(--line)}
.tabs{display:flex;flex-wrap:wrap;gap:0 26px}
.tab{height:46px;font-weight:600;color:#a3adbe;border-bottom:2px solid transparent;
  margin-bottom:-1px}
.tab:hover{color:var(--fg)}
.tab.on{color:var(--fg);border-bottom-color:var(--accent)}
.state{font-size:14px;color:var(--ok);display:flex;align-items:center;gap:14px}
.state.warn{color:var(--warn)}
#copy{font-size:14px;color:var(--accent);min-height:32px}
#copy:hover{text-decoration:underline}
section{display:none;padding-top:26px}section.on{display:block}

h2,h3{font-size:15px;font-weight:650;color:var(--fg-mid);margin-bottom:6px}
p{margin-bottom:10px;color:#dfe4ec;max-width:76ch}
p:last-child{margin-bottom:0}
ul{margin:0 0 0 18px;max-width:76ch;color:#dfe4ec}
li{margin-bottom:6px}
li:last-child{margin-bottom:0}
strong{font-weight:650}
.lead{font-size:20px;line-height:1.45;color:var(--fg);text-wrap:pretty}
.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));
  gap:20px;margin:28px 0}
.card{padding:19px 22px 21px;border-radius:var(--r);background:var(--panel);margin-bottom:16px}
.pair .card{margin:0}
.card ul+h3,.card p+h3{margin-top:18px}
.card.yes{background:#11201d}.card.yes h2{color:var(--ok)}
.card.gap,.card.flag{background:#221d13}
.card.gap h2,.card.flag h3,.card.flag h2{color:var(--warn)}
.chk{list-style:none;margin:0}
.chk li{display:flex;justify-content:space-between;gap:16px}
.chk .no{color:var(--warn)}
.chk span:last-child{color:var(--fg-dim);text-align:right}
.chk .no span:last-child{color:inherit}
.note label{display:block;font-weight:650;color:var(--fg-mid);margin-bottom:8px}
.note textarea{width:100%;min-height:92px;background:var(--panel);color:var(--fg);
  border:1px solid #2b3445;border-radius:10px;padding:12px 14px;
  font:15px/1.55 var(--sans);resize:vertical}
.save{display:block;min-height:22px;margin-top:6px;font-size:13px;color:var(--fg-dim)}
.save.warn{color:var(--warn)}
.read{white-space:pre-wrap;line-height:1.7;color:#dfe4ec;background:var(--panel);
  border-radius:var(--r);padding:26px 30px;overflow-wrap:anywhere}
embed{display:block;width:100%;height:calc(100vh - 150px);min-height:420px;
  border-radius:var(--r);background:#fff}
.empty{color:var(--fg-dim)}
.lt{width:100%;border-collapse:collapse;font-size:14px}
.lt td,.lt th{text-align:left;padding:10px 16px 10px 0;
  border-bottom:1px solid var(--line-soft);vertical-align:top}
.lt th{color:var(--fg-dim);font-weight:500}
.lt .short{white-space:nowrap}
/* ---------- what tailoring changed ---------- */
.chgs>.lead{font-weight:600;margin-bottom:22px}
.chg{padding:19px 22px 20px;border-radius:var(--r);background:var(--panel);margin-bottom:14px}
.chg h2{font-size:16px;color:var(--fg);margin-bottom:2px}
.chg.good h2{color:var(--ok)}
.chg.check{background:#221d13}.chg.check h2{color:var(--warn)}
.chg.gone .row p{color:#a3adbe}
.chg .hint{font-size:14px;color:var(--fg-dim);margin:0}
.chg .row{padding-top:12px}
.chg .row .hint{margin-top:4px;color:var(--fg-dim)}
.chg .row+.row{margin-top:14px;border-top:1px solid var(--line-soft)}
.chg .where{display:block;font-size:13px;color:var(--fg-dim)}
.chg .row p,.chg>ul{margin-bottom:0}
.chg>ul{margin-top:10px}
.chg summary{cursor:pointer;font-size:16px;font-weight:650;color:var(--fg-mid)}
.chg summary:hover{color:var(--fg)}
.chg .row b{display:block;font-size:13px;font-weight:600;color:var(--fg-mid)}
.chg .row .was{margin-bottom:10px;color:#b4bdcb}
.chg ins{text-decoration:none;background:#1b4236;color:#a5f0d3;border-radius:4px;padding:1px 4px}
.chg del{color:#e3a39c;text-decoration:line-through;text-decoration-thickness:1px}
.pills{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.pills>*{border-radius:6px!important;padding:3px 10px!important;background:#1a202c;font-size:14px}
.pills>ins{background:#1b4236}
.back{display:none}
/* A phone shows one thing at a time: the list, or the role picked from it. */
@media (max-width:980px){
  html,body{height:auto}
  body{display:block;overflow:auto}
  #pane,body.role #list{display:none}
  body.role #pane{display:block;overflow:visible}
  #list{border-right:0;min-height:100vh}
  #rows{overflow:visible}
  .search,#sort,.note textarea{font-size:16px} /* or an iPhone zooms in */
  .x,.ghead{min-height:48px}
  .item{padding-top:13px;padding-bottom:14px}
  .back{display:inline-flex;align-items:center;min-height:44px;margin-bottom:4px;
    color:var(--accent);font-weight:600}
  .phead{position:static;padding:10px 20px 18px}.pbody{padding:0 20px 48px}
  #pane h1{font-size:26px}
  .pacts{width:100%}.pacts .btn{flex:1;justify-content:center;padding:0 10px}
  .facts{grid-template-columns:1fr 1fr}
  .tabs{width:100%;gap:0;justify-content:space-between}
  .bar{border-bottom:0}.tabs{border-bottom:1px solid var(--line)}
  .state{margin-top:12px}
  section{padding-top:20px}
  .pair{grid-template-columns:1fr;gap:14px;margin:22px 0}
  .card,.chg{padding:16px 18px 18px}
  .read{padding:18px}
  /* a table too wide for the screen becomes one block per row */
  .lt,.lt tbody,.lt tr,.lt td{display:block;width:100%}
  .lt tr:first-child{display:none}
  .lt tr{padding:12px 0;border-bottom:1px solid var(--line-soft)}
  .lt td{border:0;padding:1px 0;overflow-wrap:anywhere;color:#a3adbe}
  .lt td:nth-child(1){color:var(--fg);font-weight:600}
}
/* Phones do not draw a PDF inside a page, so they get a button to it. */
.pdfopen{display:none}
@media (pointer:coarse){
  embed{display:none}
  .pdfopen{display:flex;justify-content:center;width:100%}
}
"""

JS = """
// The queue arrives best-first; that order is kept as rank0 so "best first"
// survives any other sort the page offers.
data.forEach((r,i)=>{ r.rank0 = i; });

let cur = 0, tab = 'fit';
let qs = '', sortBy = 'best';
const blobs = {};
const TABS = ['fit','letter','resume','changes','posting'];

// Where a note goes. The server writes data/feedback.json; a page opened
// straight off disk has no server to post to, so it keeps the note in this
// browser and says so rather than pretending it saved.
const LOCAL = 'autoapply-feedback';
const local = () => { try { return JSON.parse(localStorage.getItem(LOCAL)||'{}'); }
                      catch(e){ return {}; } };
function remember(key, patch){
  const all = local(); all[key] = Object.assign({}, all[key], patch);
  try { localStorage.setItem(LOCAL, JSON.stringify(all)); } catch(e){}
}
function say(msg, warn){
  const el = document.getElementById('saved');
  if(!el) return;
  el.textContent = msg; el.className = warn ? 'save warn' : 'save';
}
async function store(key, patch){
  remember(key, Object.assign({unsent: true}, patch));
  const r = data.find(x => x.key === key);
  if(r) Object.assign(r, patch);
  if(location.protocol === 'file:'){
    say('saved in this browser only — run `dashboard --serve` to write it to disk', 1);
    return;
  }
  try {
    const res = await fetch('feedback', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({[key]: patch})});
    if(!res.ok) throw new Error(res.status);
    remember(key, {unsent: false});
    say('saved to data/feedback.json');
  } catch(e){
    say('could not reach the server — kept in this browser', 1);
  }
}

// The server hands over the notes as they are now, since the page itself may
// be hours old and another device may have marked something since. What this
// browser never managed to send goes on top, and is sent again. Opened from
// disk there is no server, and the browser's own copy is all there is.
(function(){
  const all = local();
  data.forEach(r => {
    const n = all[r.key], now = live && (live[r.key] || {});
    if(now){
      r.applied = !!now.applied; r.comment = now.comment || '';
      r.updated = now.updated || '';
      if(n && n.unsent){
        const patch = {};
        for(const k of ['applied','comment']) if(n[k] !== undefined) patch[k] = n[k];
        store(r.key, patch);
      }
      return;
    }
    if(n){ if(n.comment !== undefined && !r.comment) r.comment = n.comment;
           if(n.applied !== undefined && !r.applied) r.applied = n.applied;
           if(n.applied && n.updated && !r.updated) r.updated = n.updated; } });
})();

const esc = s => (s||'').replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const or = (s, what) => esc(s) || '<span class=empty>' + what + '</span>';

const safe = s => esc(String(s === undefined || s === null ? '' : s)).replace(/"/g,'&quot;');

// ---------- what each role is, in the page's own words ----------
const CHANCE = {reasonable:['Reasonable','good'], long_shot:['Long shot','far'],
                unlikely:['Unlikely','poor']};
const chanceOf = r => CHANCE[r.chance] || [r.chance || 'Not judged','poor'];
const DIRECTION_WORD = {core:'Model work', adjacent:'Near model work',
                        software:'General software',
                        different_specialisation:'Another specialisation'};
const LEVEL_WORD = {none:'None asked', junior:'Junior', mid:'Mid', senior:'Senior'};

// Why a role is not sendable. "To fix" alone does not say what to do.
function blocker(r){
  const bits = [];
  if(!r.pdf && !r.pdf_b64) bits.push('no resume PDF');
  if(r.letter === 'missing') bits.push('no cover letter');
  else if(r.letter === 'no note') bits.push('letter unchecked');
  else if(/issue/.test(r.letter||'')) bits.push('letter: ' + r.letter);
  return bits.join(' · ');
}
const known = d => d !== null && d !== undefined;
function ago(d){
  const n = Math.round(d);
  return n <= 0 ? 'Today' : n === 1 ? 'Yesterday' : n + ' days ago';
}
function shortAge(r){
  if(!known(r.age_days)) return 'no date';
  const n = Math.round(r.age_days);
  return (r.dated === false ? 'listed ' : '') + (n <= 0 ? 'today' : n + 'd ago');
}
// The posting's own date and the day a list first carried it can disagree by
// months, and that gap is the sign of a repost or a wrong date.
function postedNote(r){
  if(r.dated === false) return known(r.age_days) ? 'first listed, no posting date' : '';
  return known(r.listed_days) && known(r.age_days)
    && Math.abs(r.listed_days - r.age_days) > 7
      ? 'first listed ' + ago(r.listed_days).toLowerCase() : '';
}
function sentText(r){
  const t = new Date(r.updated || NaN);
  if(isNaN(t)) return 'Sent';
  if(t.toDateString() === new Date().toDateString()) return 'Sent today';
  return 'Sent ' + t.toLocaleDateString('en-US', {month:'short', day:'numeric'});
}

// ---------- the list ----------
// Level first, in the order the queue ranks them. A role that cannot go out
// yet sits above the levels so it cannot hide; a sent one sits below them.
const GROUPS = [['fix','To fix'], ['entry ai','Entry AI'], ['entry swe','Entry SWE'],
                ['mid ai','Mid AI'], ['mid swe','Mid SWE'], ['senior','Senior'],
                ['unranked','Unranked'], ['sent','Sent']];
function groupOf(r){
  if(r.applied) return 'sent';
  if(!r.ready) return 'fix';
  if(/^senior/.test(r.band)) return 'senior';
  return GROUPS.some(g => g[0] === r.band) ? r.band : 'unranked';
}
// Unknown dates sort last either way: an unknown is not a fresh posting.
const ageKey = r => known(r.age_days) ? r.age_days : 1e9;
const SORTS = {
  best:    (a,b) => a.rank0 - b.rank0,
  newest:  (a,b) => ageKey(a) - ageKey(b) || a.rank0 - b.rank0,
  oldest:  (a,b) => (ageKey(a) === 1e9) - (ageKey(b) === 1e9)
                    || ageKey(b) - ageKey(a) || a.rank0 - b.rank0,
  company: (a,b) => (a.company||'').toLowerCase()
                      .localeCompare((b.company||'').toLowerCase())
                    || a.rank0 - b.rank0,
};
const matches = r => !qs || ((r.company||'') + ' ' + (r.title||'') + ' '
                             + (r.location||'')).toLowerCase().includes(qs);

// "7 roles, 5 reasonable": the best chance in the level, so a folded line
// still says whether it is worth opening.
function summary(rows){
  const n = rows.length + (rows.length === 1 ? ' role' : ' roles');
  for(const [key, one, many] of [['reasonable','reasonable','reasonable'],
        ['long_shot','long shot','long shots'], ['unlikely','unlikely','unlikely']]){
    const k = rows.filter(r => r.chance === key).length;
    if(!k) continue;
    if(k === rows.length) return n + ', ' + (k === 1 ? one : 'all ' + many);
    return n + ', ' + k + ' ' + (k === 1 ? one : many);
  }
  return n;
}
function rowHtml(i, group){
  const r = data[i], [word, tone] = chanceOf(r);
  const right = r.applied ? `<i>${esc(sentText(r))}</i>`
                          : `<i class=${tone}><strong>${esc(word)}</strong></i>`;
  return `<button class="item${r.applied?' done':''}${i===cur?' on':''}" data-i="${i}">
    <span class=ti><b title="${safe(r.title)}">${esc(r.title)}</b>${right}</span>
    <span class=co><b>${esc(r.company)}${r.location ? ' · ' + esc(r.location) : ''}</b>
      ${r.applied ? '' : `<i>${esc(shortAge(r))}</i>`}</span>
    ${group === 'fix' ? `<span class=why>${esc(blocker(r) || 'see the checklist')}</span>` : ''}
  </button>`;
}

let view = [];                         // data indices, in display order
let open = null;                       // which groups are unfolded
let nextUp = null;                     // where j goes after a role is marked sent
function buildList(){
  const by = {};
  data.map((r,i)=>i).filter(i => matches(data[i]))
      .sort((x,y) => SORTS[sortBy](data[x], data[y]))
      .forEach(i => { const g = groupOf(data[i]); (by[g] = by[g] || []).push(i); });
  const shown = GROUPS.filter(([g]) => by[g]);
  view = shown.flatMap(([g]) => by[g]);
  if(!open){
    const first = shown.find(([g]) => g !== 'fix' && g !== 'sent');
    open = new Set(['fix', 'sent', first && first[0]]);
  }
  if(!view.includes(cur) && view.length) cur = view[0];

  const el = document.getElementById('rows');
  if(data.length) el.innerHTML = shown.map(([g, name]) => {
    const on = !!qs || open.has(g);
    const note = g === 'fix' || g === 'sent' ? by[g].length
                                             : summary(by[g].map(i => data[i]));
    return `<button class="ghead ${g}${on?' open':''}" data-g="${g}" aria-expanded=${on}>`
      + `<span class=g>${name}</span><span class=n>${note}</span></button>`
      + (on ? by[g].map(i => rowHtml(i, g)).join('') : '');
  }).join('') || '<div class=none>No role matches this search.</div>';
  el.querySelectorAll('.item').forEach(node =>
    node.onclick = () => { cur = +node.dataset.i; nextUp = null; paintList(); paint(); toPane(); });
  el.querySelectorAll('.ghead').forEach(node => node.onclick = () => {
    const g = node.dataset.g;
    if(!open.delete(g)) open.add(g);
    buildList();
  });
  const sent = data.filter(r => r.applied).length;
  document.getElementById('n-ready').textContent =
    data.filter(r => r.ready && !r.applied).length;
  document.getElementById('n-applied').textContent = sent;
}
function paintList(){
  document.querySelectorAll('#rows .item').forEach(el =>
    el.classList.toggle('on', +el.dataset.i === cur));
}
function reveal(){
  const el = document.querySelector('#rows .item[data-i="'+cur+'"]');
  if(el) el.scrollIntoView({block:'nearest'});
}

function toggleApplied(i){
  const r = data[i];
  // The row is about to leave its place, so j should carry on from there.
  nextUp = r.applied ? null : view[view.indexOf(i) + 1];
  r.applied = !r.applied;
  r.updated = new Date().toISOString();
  remember(r.key, {updated: r.updated});
  store(r.key, {applied: r.applied});
  buildList(); paint();
}

// Chrome refuses to embed one file:// document inside another, so the bytes
// travel in the page and become a blob here, which it does accept. Built
// once per role, on the first look at its resume.
function blobFor(i, kind){
  // Two PDFs per role now, so the cache is keyed by both.
  const at = (kind || 'resume') + ':' + i;
  if(blobs[at]) return blobs[at];
  const b64 = data[i] && data[i][kind === 'letter' ? 'letter_pdf_b64'
                                                  : 'pdf_b64'];
  if(!b64) return '';
  const bin = atob(b64), bytes = new Uint8Array(bin.length);
  for(let n=0;n<bin.length;n++) bytes[n] = bin.charCodeAt(n);
  blobs[at] = URL.createObjectURL(new Blob([bytes], {type:'application/pdf'}));
  return blobs[at];
}

// ---------- the role ----------
function facts(r){
  const [word, tone] = chanceOf(r), note = postedNote(r);
  return `<div class=facts>
    <div><span>Your chance</span><b class=${tone}>${esc(word)}</b></div>
    <div><span>Level</span><b>${esc(LEVEL_WORD[r.tenure] || r.tenure || 'Not stated')}</b></div>
    <div><span>The work</span><b>${esc(DIRECTION_WORD[r.direction] || r.direction || 'Not judged')}</b></div>
    <div><span>Posted</span><b>${known(r.age_days) ? ago(r.age_days) : 'No date'}</b>
      ${note ? `<span>${esc(note)}</span>` : ''}</div>
  </div>`;
}

// Only drawn when something is missing: all ticks is one line, not a card.
function checklist(r){
  const hasPdf = !!(r.pdf || r.pdf_b64);
  const letterOk = r.letter === 'clean' || r.letter === 'cut';
  const rows = [
    [hasPdf, 'Tailored resume', hasPdf ? 'PDF in the folder'
      : 'rerun tailor --overwrite for this role'],
    [letterOk, 'Cover letter',
      r.letter === 'missing' ? 'nothing on disk'
        : r.letter === 'no note' ? 'written, never checked'
        : letterOk ? 'clean' : r.letter || 'unknown'],
    [!r.letter_issues.length, 'Letter rules',
      r.letter_issues.length ? r.letter_issues.length + ' to fix' : 'nothing flagged'],
    [!!r.url, 'Posting link', r.url ? 'recorded' : 'no URL recorded'],
  ];
  return '<div class="card flag"><h2>Before it can go out</h2><ul class=chk>'
    + rows.map(([ok,name,note]) => `<li class="${ok?'':'no'}">`
      + `<span>${ok?'✓':'!'} ${esc(name)}</span><span>${esc(note)}</span></li>`).join('')
    + '</ul></div>';
}

function paint(){
  document.querySelectorAll('.x').forEach(b => b.classList.remove('on'));
  const r = data[cur];
  const pane = document.getElementById('pane');
  if(!r){ pane.innerHTML = ''; return; }
  const gaps = r.gaps.length
    ? '<ul>'+r.gaps.map(g=>'<li>'+esc(g)+'</li>').join('')+'</ul>'
    : '<p class=empty>None recorded.</p>';
  const label = {fit:'Fit', letter:'Letter', resume:'Resume',
                 changes:'Changes', posting:'Posting'};
  const good = r.ready && !!r.url && !r.letter_issues.length;
  const fits = r.chance === 'reasonable';
  pane.innerHTML = `
    <div class=phead>${BACK}<div class=ptop>
      <div>
        <div class=co2>${esc(r.company)}${r.location? ' · '+esc(r.location):''}</div>
        <h1>${esc(r.title)}</h1>
      </div>
      <div class=pacts>
        ${r.url ? `<a class="btn pri" href="${safe(r.url)}" title="Shortcut: o" target=_blank rel=noopener>Open posting</a>` : ''}
        <button class="btn${r.applied?' done':''}" id=mark title="Shortcut: a">
          ${r.applied ? '✓ ' + esc(sentText(r)) + ', undo' : 'Mark applied'}</button>
      </div>
    </div></div>
    <div class=pbody>
    ${facts(r)}
    <div class=bar>
      <div class=tabs>${TABS.map(t =>
        `<button class="tab${t===tab?' on':''}" data-t="${t}" aria-pressed=${t===tab}>${label[t]}</button>`).join('')}</div>
      <div class="state${good?'':' warn'}">
        ${good ? '✓ Resume and letter ready' : 'Not ready to send'}
        <button id=copy title="${safe(r.folder || r.key)}">Copy folder name</button></div>
    </div>
    <section class="${tab==='fit'?'on':''}">
      ${good || r.applied ? '' : checklist(r)}
      <h2>What you'd do</h2><p class=lead>${or(r.first, 'Not recorded.')}</p>
      <div class=pair>
        <div class="card${fits?' yes':''}">
          <h2>${fits ? 'Why it fits' : "The screener's take"}</h2>
          <p>${or(r.reasoning, 'Not recorded.')}</p></div>
        <div class="card gap"><h2>What you're missing</h2>${gaps}</div>
      </div>
      <div class=note>
        <label for=comment>Did the screener get this wrong?</label>
        <textarea id=comment placeholder="Say why this is, or isn't, a good find">${esc(r.comment||'')}</textarea>
        <span class=save id=saved></span>
      </div>
    </section>
    <section class="${tab==='letter'?'on':''}">
      ${r.letter_issues.length? '<div class="card flag"><h3>Still breaks a rule</h3><ul>'+
         r.letter_issues.map(i=>'<li>'+esc(i)+'</li>').join('')+'</ul></div>' : ''}
      ${r.letter_pdf_b64? '<embed id=letterpdf type="application/pdf"><a class="btn pdfopen" id=letterlink target=_blank>Open cover letter</a>'
        : r.letter_pdf? '<div class=card><p class=empty>The letter PDF is '
            +'too large to embed. <a href="'+safe(r.letter_pdf)+'" '
            +'target=_blank rel=noopener>Open it</a>.</p></div>'
        : r.letter_text? '<div class=card><p class=empty>No letter PDF — '
            +'pdflatex did not run for this one.</p></div>'
            +'<div class=read>'+esc(r.letter_text)+'</div>'
        : '<div class=card><p class=empty>No cover letter on disk. Run '
          +'<code>python -m autoapply tailor</code>.</p></div>'}
    </section>
    <section class="${tab==='resume'?'on':''}">
      ${r.pdf_b64? '<embed id=pdf type="application/pdf"><a class="btn pdfopen" id=pdflink target=_blank>Open resume</a>'
        : r.pdf? '<div class=card><p class=empty>The PDF is too large to embed. '
            +'<a href="'+safe(r.pdf)+'" target=_blank rel=noopener>Open it</a>.</p></div>'
        : '<div class=card><p class=empty>No PDF — pdflatex did not run. '
            +'Re-run <code>tailor --overwrite</code> for this role.</p></div>'}
    </section>
    <section class="${tab==='changes'?'on':''}">
      <div class=chgs>${r.changes}</div>
    </section>
    <section class="${tab==='posting'?'on':''}">
      ${r.body? '<div class=read>'+esc(r.body)+'</div>'
        : '<div class=card><p class=empty>No posting text cached.</p></div>'}
    </section>
    </div>`;
  document.querySelectorAll('.tab').forEach(el=>
    el.onclick=()=>{tab=el.dataset.t;paint();});
  // Served over HTTP the file can be embedded by path, and the blob is
  // only needed for the file:// case Chrome refuses. Same bytes either
  // way; this just avoids decoding 14MB of base64 to show two pages.
  const served = location.protocol !== 'file:';
  const src = (kind, field) => (served && r[field]) ? r[field]
                                                    : blobFor(cur, kind);
  const frame = document.getElementById('pdf');
  if(frame) frame.src = document.getElementById('pdflink').href = src('resume', 'pdf');
  const letterFrame = document.getElementById('letterpdf');
  if(letterFrame) letterFrame.src =
    document.getElementById('letterlink').href = src('letter', 'letter_pdf');

  const mark = document.getElementById('mark');
  if(mark) mark.onclick = () => toggleApplied(cur);

  const copy = document.getElementById('copy');
  if(copy) copy.onclick = () => {
    const path = r.folder || r.key;
    if(navigator.clipboard) navigator.clipboard.writeText(path);
    copy.textContent = 'Copied';
    setTimeout(()=>{ copy.textContent = 'Copy folder name'; }, 1200);
  };

  const box = document.getElementById('comment');
  if(box){
    let timer;
    box.oninput = () => { clearTimeout(timer); say('…');
      timer = setTimeout(()=>store(r.key, {comment: box.value}), 600); };
    box.onblur = () => { clearTimeout(timer); store(r.key, {comment: box.value}); };
  }
}

// ---------- phone: list, then role, then back ----------
let listAt = 0;                        // where the list was scrolled to
function toPane(){
  if(!matchMedia('(max-width:980px)').matches) return;
  if(!document.body.classList.contains('role')){
    listAt = scrollY;
    history.pushState({role: 1}, '');  // so the phone's own back works too
    document.body.classList.add('role');
  }
  scrollTo(0, 0);
}
const BACK = '<button class=back onclick="history.back()">‹ All roles</button>';
addEventListener('popstate', () => {
  document.body.classList.remove('role');
  scrollTo(0, listAt);
});

// ---------- controls ----------
const q = document.getElementById('q');
q.oninput = () => { qs = q.value.trim().toLowerCase(); buildList(); paint(); };
document.getElementById('sort').onchange = e => {
  sortBy = e.target.value; buildList(); reveal(); };

function step(d){
  // Walk the list as it is shown, opening a folded level on the way in.
  const at = view.indexOf(cur);
  const next = d > 0 && nextUp !== null ? nextUp : view[at < 0 ? 0 : at + d];
  if(next === undefined) return;
  nextUp = null;
  cur = next; open.add(groupOf(data[cur])); buildList(); paint(); reveal();
}
document.addEventListener('keydown', e => {
  // The comment box takes precedence: j and k are letters before shortcuts.
  if(e.target && /^(TEXTAREA|INPUT|SELECT)$/.test(e.target.tagName)){
    if(e.key === 'Escape') e.target.blur();
    return;
  }
  if(e.metaKey || e.ctrlKey || e.altKey) return;
  if(e.key === '/'){ e.preventDefault(); q.focus(); return; }
  if(e.key === 'j' || e.key === 'ArrowDown'){ e.preventDefault(); step(1); }
  if(e.key === 'k' || e.key === 'ArrowUp'){ e.preventDefault(); step(-1); }
  if(e.key === 'o' && data[cur]) window.open(data[cur].url, '_blank');
  if(e.key === 'a' && data[cur]) toggleApplied(cur);
  if(e.key >= '1' && e.key <= '5'){ tab = TABS[+e.key - 1]; paint(); }
});

// ---------- the lists that are not tailored roles ----------
const LISTS = {
  hand: ['Check by hand', 'No reader here covers these companies, so open the link yourself.',
         ['Company','Role','Where','Date','Found in'],
         r => [r.company, link(r.link, r.title), r.location,
               (r.listed ? 'first listed ' : '') + r.date, r.source]],
  old: ['Too old', 'Still open when last read, but old. Senior titles are left out.',
        ['Company','Role','Where','Age'],
        r => [r.company, link(r.url, r.title), r.location, r.age]],
  companies: ['New companies', 'Others from the GitHub lists are added automatically. These wait for you: Workday companies and any on the ask-first list.',
        ['Company','System','Example role','To add it'],
        r => [r.company, r.source, link(r.url, r.example), 'python -m autoapply add ' + r.url]],
  rules: ['Suggested rules', 'From your comments. None is used for other roles until you say yes.',
        ['Rule','From','To use it'],
        r => [r.text, r.from, 'python -m autoapply rules --yes ' + r.number]],
};
const link = (u, t) => /^https?:/.test(u||'')
  ? {html:'<a href="'+safe(u)+'" target=_blank rel=noopener>'+safe(t)+'</a>'} : t;
document.querySelectorAll('.x').forEach(el => el.onclick = () => {
  const [name, why, heads, cells] = LISTS[el.dataset.x];
  document.querySelectorAll('.x').forEach(b => b.classList.toggle('on', b === el));
  document.getElementById('pane').innerHTML = '<div class=phead>' + BACK + '<h1>' + name
    + '</h1><div class=sub>' + why + '</div></div><div class=pbody><table class=lt><tr>'
    + heads.map(h => '<th>'+h+'</th>').join('') + '</tr>'
    + lists[el.dataset.x].map(r => '<tr>' + cells(r).map(c =>
        (c && c.html ? '<td>' + c.html
          : '<td' + (String(c).length < 12 ? ' class=short' : '') + '>' + safe(c)) + '</td>').join('') + '</tr>').join('')
    + '</table></div>';
  toPane();
});

buildList();
paint();
"""


# Above this a resume is not a resume. One page of LaTeX is ~140 KB; the cap
# is there so a stray 50 MB file cannot make the dashboard unopenable.
PDF_EMBED_CAP = 4 * 1024 * 1024

def _you(text: str) -> str:
    """The screener writes about Ervin; the page talks to him.

    Done here rather than in the prompt so the roles already judged read the
    same way, and so a wording change cannot move a verdict.
    """
    verbs = {"has": "have", "is": "are", "was": "were", "does": "do"}

    def verb(m: re.Match) -> str:
        word = m.group(3)
        if word in verbs:
            word = verbs[word]
        elif word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        return "you" + (m.group(2) or "") + " " + word

    text = re.sub(r"\bErvin[’']s\b|\b[Hh]is\b", "your", text or "")
    text = re.sub(r"\b(Ervin|[Hh]e)( also)? ([a-z]+)\b", verb, text)
    text = re.sub(r"\bhimself\b", "yourself", text)
    text = re.sub(r"\bhim\b|\bErvin\b", "you", text)
    return re.sub(r"(^|[.!?]\s+)you", lambda m: m.group(1) + "You", text)


def _payload(roles: List[dict]) -> str:
    """JSON for the page, safe to sit inside a <script> tag.

    A posting body containing </script> would otherwise close the tag early
    and spill the rest of the data onto the page as text.
    """
    return (json.dumps(roles)
            .replace("</", "<\\/")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def _ready(role: dict) -> bool:
    """Sendable as it stands: a PDF to attach and a letter that breaks no rule."""
    return bool(role.get("pdf")) and role.get("letter") in ("clean", "cut")


# The list is built in the page, so the only row the server writes is
# the one that has to be readable when there is nothing to build.
EMPTY = ('<div class=none>Nothing in the queue. Run '
         '<code>python -m autoapply tailor --all</code>.</div>')

SORTS = [("best", "Best first"), ("newest", "Newest posting"),
         ("oldest", "Oldest posting"), ("company", "Company A–Z")]

def _options(pairs: List[tuple], chosen: str) -> str:
    return "".join(
        f'<option value="{html.escape(v)}"'
        f'{" selected" if v == chosen else ""}>{html.escape(name)}</option>'
        for v, name in pairs)


def render(roles: List[dict], when: datetime | None = None,
           lists: dict | None = None) -> str:
    """`lists` holds what is not a tailored role: "hand" (jobs to open
    himself), "old" (past the age limit) and "companies" (not added yet)."""
    when = when or datetime.now()
    lists = {k: (lists or {}).get(k) or [] for k in ("hand", "old", "companies", "rules")}
    side = "".join(
        f'<button class=x data-x={k}>{name}<span class=n>{len(lists[k])}</span></button>'
        for k, name in (("hand", "Check by hand"), ("old", "Too old"),
                        ("companies", "New companies"),
                        ("rules", "Suggested rules")) if lists[k])
    roles = [dict(r, ready=r.get("ready", _ready(r)),
                  gaps=[_you(g) for g in r.get("gaps") or []],
                  reasoning=_you(r.get("reasoning", "")),
                  letter_issues=r.get("letter_issues") or [],
                  band=r.get("band") or "",
                  applied=bool(r.get("applied")),
                  comment=r.get("comment") or "")
             for r in roles]
    applied = sum(1 for r in roles if r["applied"])
    ready = sum(1 for r in roles if r["ready"] and not r["applied"])
    payload = _payload(roles)
    return f"""<!DOCTYPE html>
<html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Apply queue — {when.date().isoformat()}</title>
<link rel=icon type="image/svg+xml" href="{ICON_HREF}">
<style>{CSS}</style></head><body>
<aside id=list>
  <div class=shead>
    <div class=count>
      <strong><b id=n-ready>{ready}</b> to send</strong>
      <span><b id=n-applied>{applied}</b> sent · updated {when.strftime("%b")} {when.day}</span></div>
    <div class=ctrls>
      <input id=q class=search type=search placeholder="Search" title="Shortcut: /"
        aria-label="Search company, role or place" autocomplete=off spellcheck=false>
      <select id=sort aria-label="Sort">{_options(SORTS, "best")}</select>
    </div>
  </div>
  <div id=rows>{'' if roles else EMPTY}</div>
  {f'<div class=xs>{side}</div>' if side else ''}
</aside>
<main id=pane></main>
<script>
const data = {payload};
const live = null;
const lists = {_payload(lists)};
{JS}
</script>
</body></html>"""


def served_page(page: str, notes: dict) -> str:
    """The page as the server sends it: light, and up to date.

    Over http each PDF is fetched when its tab is opened, so the bytes that a
    file:// page has to carry are 13 of its 14 MB for nothing on a phone. And
    the notes are read now, not when the page was written, or a role marked
    sent on the phone would still be waiting on the laptop.
    """
    page = re.sub(r'"((?:letter_)?pdf_b64)": "[^"]+"', r'"\1": "served"', page)
    return page.replace("const live = null;",
                        f"const live = {_payload(notes)};", 1)


def collect(folder: Path, limit: int = 14000) -> dict:
    """Everything the page shows for one role, read from its own folder."""
    letter = folder / "cover-letter.txt"
    changes = folder / "resume-changes.md"
    pdf = folder / "Ervin_Samuel_resume.pdf"
    letter_pdf = folder / "cover-letter.pdf"
    text = letter.read_text()[:limit] if letter.exists() else ""
    return {
        "letter_text": text,
        "letter_plain": text,
        "words": len(text.split()),
        "changes": changes_html(changes.read_text()[:limit]
                                 if changes.exists() else ""),
        # Relative, so the links resolve when the page is opened from disk.
        "pdf": f"./{folder.name}/{pdf.name}" if pdf.exists() else "",
        # And the bytes, because Chrome will not embed one file:// document
        # inside another however much access macOS has granted. Handed to
        # the page as base64 and turned into a blob there, which Chrome's
        # PDF viewer accepts from a file:// page.
        "pdf_b64": (base64.b64encode(pdf.read_bytes()).decode()
                    if pdf.exists() and pdf.stat().st_size <= PDF_EMBED_CAP
                    else ""),
        # The letter is what gets read first at the other end, so the
        # page shows the compiled page rather than the .txt it was
        # built from. The text is still carried: it is the fallback
        # when a compile failed, and it is what the find box searches.
        "letter_pdf": (f"./{folder.name}/{letter_pdf.name}"
                       if letter_pdf.exists() else ""),
        "letter_pdf_b64": (base64.b64encode(letter_pdf.read_bytes()).decode()
                           if letter_pdf.exists()
                           and letter_pdf.stat().st_size <= PDF_EMBED_CAP
                           else ""),
    }
