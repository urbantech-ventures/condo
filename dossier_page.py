"""Dossier page HTML for .condo web directory."""
from navbar import navbar_css, navbar_html

DOSSIER_PAGE = '''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>.condo - Dossier</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Sans:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap">
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Serif:ital,wght@0,400;0,700;1,400&family=Noto+Sans:wght@400;500;600;700;800&family=Noto+Sans+Mono:wght@700;900&display=swap');
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Noto Sans',Inter,sans-serif;background:#fafafa;color:#1e1e1e;font-size:13px;min-height:100vh}
''' + navbar_css() + '''
.search-area{max-width:800px;margin:40px auto 0;padding:0 28px;text-align:center}
.search-area h1{font-family:'Noto Sans Mono',Consolas,monospace;font-size:28px;font-weight:700;letter-spacing:-0.02em;margin-bottom:6px}
.search-area p{font-size:13px;color:#888;margin-bottom:20px}
.search-box{position:relative;max-width:560px;margin:0 auto}
.search-box input{width:100%;padding:14px 20px 14px 44px;border:2px solid #e0e0e0;border-radius:12px;font-size:15px;background:white;outline:none;transition:border-color .2s;font-family:inherit}
.search-box input:focus{border-color:#1e1e1e}
.search-box .icon{position:absolute;left:16px;top:50%;transform:translateY(-50%);color:#bbb;font-size:16px;pointer-events:none}
.search-box .dd{position:absolute;top:100%;left:0;right:0;background:white;border:1px solid #e0e0e0;border-radius:10px;max-height:300px;overflow-y:auto;z-index:50;display:none;box-shadow:0 12px 36px rgba(0,0,0,0.12);margin-top:4px}
.search-box .dd.open{display:block}
.dd-item{padding:10px 16px;cursor:pointer;display:flex;align-items:center;gap:12px;transition:background .1s;border-bottom:1px solid #f5f5f5}
.dd-item:last-child{border-bottom:none}
.dd-item:hover{background:#f8f8f8}
.dd-item .dd-badge{font-size:9px;padding:2px 8px;border-radius:10px;font-weight:700;flex-shrink:0}
.dd-item .dd-badge.site{background:#e8f5e9;color:#2e7d32}
.dd-item .dd-badge.ticker{background:#e3f2fd;color:#1565c0}
.dd-item .dd-title{font-weight:600;font-size:13px}
.dd-item .dd-sub{font-size:11px;color:#999}
.recent-pills{display:flex;flex-wrap:wrap;gap:6px;justify-content:center;margin-top:16px;max-width:560px;margin-left:auto;margin-right:auto}
.recent-pill{padding:5px 14px;border-radius:16px;font-size:11px;font-weight:600;background:#f0f0f0;color:#555;cursor:pointer;transition:all .15s;border:none;font-family:inherit}
.recent-pill:hover{background:#e0e0e0;color:#1e1e1e}
.loading{text-align:center;padding:80px 20px;color:#999}
.loading .spin{display:inline-block;width:28px;height:28px;border:3px solid #e0e0e0;border-top-color:#1e1e1e;border-radius:50%;animation:spin .8s linear infinite;margin-bottom:12px}
@keyframes spin{to{transform:rotate(360deg)}}
.report{max-width:900px;margin:0 auto;padding:32px 28px 120px}
.report-header{border-bottom:2px solid #1e1e1e;padding-bottom:20px;margin-bottom:28px}
.report-header h1{font-family:'Noto Sans Mono',Consolas,monospace;font-size:30px;font-weight:700;letter-spacing:-0.02em;line-height:1.2}
.report-header .subtitle{font-size:14px;color:#888;margin-top:4px}
.report-header .meta{display:flex;align-items:center;gap:12px;margin-top:12px;flex-wrap:wrap}
.badge{display:inline-flex;align-items:center;padding:4px 14px;border-radius:16px;font-size:12px;font-weight:700}
.badge-rating{font-size:22px;padding:6px 18px;border-radius:20px;font-weight:800}
.badge-green{background:#dcfce7;color:#16a34a}
.badge-yellow{background:#fef3c7;color:#b45309}
.badge-red{background:#fee2e2;color:#dc2626}
.badge-blue{background:#dbeafe;color:#2563eb}
.badge-gray{background:#f3f3f3;color:#666}
.badge-dark{background:#1e1e1e;color:#fff}
.section{margin-bottom:32px}
.section-title{font-family:'Noto Sans Mono',Consolas,monospace;font-size:18px;font-weight:700;color:#1e1e1e;margin-bottom:14px;padding-bottom:8px;border-bottom:1px solid #e8e8e8}
.section-title .num{color:#bbb;margin-right:6px;font-family:'Noto Sans Mono',monospace;font-size:14px}
.cat-bar-row{display:flex;align-items:center;gap:10px;margin-bottom:6px}
.cat-bar-label{width:140px;font-size:12px;font-weight:600;text-align:right;color:#555;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cat-bar-track{flex:1;height:20px;background:#f0f0f0;border-radius:10px;overflow:hidden}
.cat-bar-fill{height:100%;border-radius:10px;transition:width .6s ease;min-width:2px}
.cat-bar-val{width:36px;font-size:12px;font-weight:700;color:#555;text-align:right}
.fin-grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.fin-card{background:white;border:1px solid #eee;border-radius:12px;padding:20px}
.fin-price{font-size:28px;font-weight:800;letter-spacing:-0.02em}
.fin-change{font-size:15px;font-weight:700;margin-left:8px}
.fin-up{color:#16a34a}.fin-down{color:#dc2626}.fin-flat{color:#888}
.fin-metric{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid #f5f5f5;font-size:12px}
.fin-metric:last-child{border-bottom:none}
.fin-metric .label{color:#888}.fin-metric .value{font-weight:600}
.chart-wrap{background:white;border:1px solid #eee;border-radius:12px;padding:16px;margin-top:16px}
.chart-wrap canvas{width:100%;height:180px}
.comp-row{display:flex;align-items:center;gap:12px;padding:10px 14px;background:white;border-radius:10px;margin-bottom:4px;border:1px solid #f0f0f0;transition:transform .15s}
.comp-row:hover{transform:translateX(3px)}
.comp-rank{width:22px;font-size:12px;font-weight:700;color:#bbb;text-align:center;flex-shrink:0}
.comp-info{flex:1;min-width:0}
.comp-name{font-size:13px;font-weight:600}
.comp-host{font-size:11px;color:#999}
.comp-sim-bar{width:60px;height:8px;background:#f0f0f0;border-radius:4px;overflow:hidden}
.comp-sim-fill{height:100%;border-radius:4px;background:linear-gradient(90deg,#818cf8,#4f46e5)}
.comp-sim-val{font-size:11px;font-weight:700;color:#4f46e5;text-align:right;width:40px}
.comp-rating{font-size:14px;font-weight:800;width:36px;text-align:center}
.scatter-wrap{background:white;border:1px solid #eee;border-radius:12px;padding:16px;margin-top:16px}
.scatter-wrap canvas{width:100%;height:280px}
.kw-grid{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:16px}
.kw-tag{font-size:11px;padding:3px 10px;border-radius:12px;font-weight:500;cursor:default}
.kw-unique{background:#dcfce7;color:#16a34a}
.kw-shared{background:#dbeafe;color:#2563eb}
.kw-weak{background:#f3f3f3;color:#888}
.kw-strength-row{display:flex;align-items:center;gap:8px;padding:4px 0;font-size:12px}
.kw-strength-word{width:120px;font-weight:600;color:#333}
.kw-strength-bar{flex:1;height:6px;background:#f0f0f0;border-radius:3px;overflow:hidden}
.kw-strength-fill{height:100%;border-radius:3px;background:#4f46e5}
.kw-strength-val{width:20px;text-align:right;font-size:10px;color:#888}
.ai-block{background:white;border:1px solid #eee;border-radius:12px;padding:24px 28px;font-size:13px;line-height:1.8}
.ai-block h2{font-family:'Noto Sans Mono',Consolas,monospace;font-size:16px;font-weight:700;color:#1e1e1e;margin:18px 0 8px}
.ai-block h2:first-child{margin-top:0}
.ai-block ul{margin:6px 0 6px 20px}.ai-block li{margin:3px 0}.ai-block p{margin:6px 0}
.network-wrap{background:white;border:1px solid #eee;border-radius:12px;padding:16px;position:relative}
.network-wrap canvas{width:100%;height:340px}
.action-bar{position:fixed;bottom:0;left:0;right:0;background:white;border-top:1px solid #e8e8e8;padding:10px 28px;display:flex;align-items:center;justify-content:center;gap:10px;z-index:100;box-shadow:0 -4px 16px rgba(0,0,0,0.04)}
.action-bar.hidden{display:none}
.act-btn{padding:8px 18px;border-radius:8px;font-size:12px;font-weight:600;cursor:pointer;border:1px solid #ddd;background:white;color:#555;transition:all .15s;text-decoration:none;display:inline-flex;align-items:center;gap:6px;font-family:inherit}
.act-btn:hover{background:#f3f3f3;color:#1e1e1e;border-color:#ccc}
.act-btn.primary{background:#1e1e1e;color:white;border-color:#1e1e1e}
.act-btn.primary:hover{background:#333}
/* ── Trading Dashboard — playful dark theme ── */
.broker-card{background:#1a1a2e;border:2px solid #2a2a4e;border-radius:16px;padding:24px;text-align:center;display:flex;flex-direction:column;gap:8px;min-width:180px;flex:1;max-width:260px;transition:all .25s;cursor:pointer;position:relative;overflow:hidden}
.broker-card::before{content:'';position:absolute;top:0;left:0;right:0;height:3px;background:var(--bc);opacity:0;transition:opacity .25s}
.broker-card:hover{transform:translateY(-4px);box-shadow:0 8px 30px var(--bs);border-color:var(--bc)}.broker-card:hover::before{opacity:1}
.broker-card .bc-icon{font-family:'Noto Sans Mono',monospace;font-size:12px;font-weight:900;background:var(--bc);color:#fff;padding:6px 14px;border-radius:20px;display:inline-block;margin:0 auto 6px;letter-spacing:-0.04em}
.broker-card strong{font-size:16px;font-weight:800;color:#e0e0e0;letter-spacing:-0.02em}
.broker-card span{font-size:12px;color:#777}
.broker-card a{font-size:12px;color:var(--bc);text-decoration:none;font-weight:700;margin-top:6px;transition:color .15s}
.broker-card a:hover{color:#fff}
.badge.coming-soon{background:rgba(255,255,255,0.06);color:#555;font-size:10px;padding:3px 10px;border-radius:10px}
.badge.paper-badge{background:rgba(22,163,74,0.15);color:#4ade80;font-size:10px;padding:3px 10px;border-radius:10px}
.trading-account{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:20px}
.ta-stat{background:#1a1a2e;border:1px solid #2a2a4e;border-radius:12px;padding:16px 20px;flex:1;min-width:140px;display:flex;flex-direction:column;gap:6px;transition:border-color .2s}
.ta-stat:hover{border-color:#4a4a6e}
.ta-stat span{font-size:10px;color:#666;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;font-family:'Noto Sans Mono',monospace}
.ta-stat strong{font-size:24px;font-weight:900;color:#e0e0e0;letter-spacing:-0.03em;font-family:'Noto Sans Mono',monospace}
.trading-position{background:#1a1a2e;border:1px solid #2a2a4e;border-radius:12px;padding:18px 22px;margin-bottom:16px}
.trading-position .tp-row{display:flex;justify-content:space-between;align-items:center;padding:5px 0;font-size:13px}
.trading-position .tp-label{color:#666;font-family:'Noto Sans Mono',monospace;font-size:11px;text-transform:uppercase;letter-spacing:0.04em}.trading-position .tp-val{font-weight:700;color:#ccc}
.tp-pnl-up{color:#4ade80!important;font-weight:900!important;font-size:18px!important}.tp-pnl-down{color:#f87171!important;font-weight:900!important;font-size:18px!important}
.trading-order{background:#1a1a2e;border:1px solid #2a2a4e;border-radius:14px;padding:22px;margin-bottom:16px}
.order-tabs{display:flex;gap:0;margin-bottom:18px;border-radius:10px;overflow:hidden;border:none;background:#0f0f1e}
.order-tabs button{flex:1;padding:12px;border:none;background:transparent;font-size:13px;font-weight:800;cursor:pointer;font-family:'Noto Sans Mono',monospace;transition:all .2s;color:#555;border-bottom:3px solid transparent;text-transform:uppercase;letter-spacing:0.06em}
.order-tabs button.active[data-side="buy"]{background:rgba(22,163,74,0.1);color:#4ade80;border-bottom-color:#4ade80;text-shadow:0 0 20px rgba(74,222,128,0.3)}
.order-tabs button.active[data-side="sell"]{background:rgba(220,38,38,0.1);color:#f87171;border-bottom-color:#f87171;text-shadow:0 0 20px rgba(248,113,113,0.3)}
.order-tabs button:hover:not(.active){color:#999;background:rgba(255,255,255,0.03)}
.order-form label{display:block;font-size:10px;font-weight:700;color:#555;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:5px;margin-top:14px;font-family:'Noto Sans Mono',monospace}
.order-form label:first-child{margin-top:0}
.order-form input,.order-form select{width:100%;padding:11px 16px;border:1px solid #2a2a4e;border-radius:10px;font-size:15px;font-family:'Noto Sans Mono',monospace;outline:none;transition:all .2s;background:#0f0f1e;color:#e0e0e0;font-weight:600}
.order-form input:focus,.order-form select:focus{border-color:#ff8c00;box-shadow:0 0 12px rgba(255,140,0,0.15)}
.order-form select option{background:#1a1a2e;color:#e0e0e0}
.order-submit{width:100%;padding:14px;border:none;border-radius:10px;font-size:14px;font-weight:800;cursor:pointer;font-family:'Noto Sans Mono',monospace;margin-top:18px;transition:all .2s;color:white;text-transform:uppercase;letter-spacing:0.06em}
.order-submit.buy-btn{background:#16a34a;box-shadow:0 4px 20px rgba(22,163,74,0.3)}.order-submit.buy-btn:hover{background:#15803d;box-shadow:0 6px 28px rgba(22,163,74,0.4);transform:translateY(-1px)}
.order-submit.sell-btn{background:#dc2626;box-shadow:0 4px 20px rgba(220,38,38,0.3)}.order-submit.sell-btn:hover{background:#b91c1c;box-shadow:0 6px 28px rgba(220,38,38,0.4);transform:translateY(-1px)}
@keyframes pulse-glow{0%,100%{box-shadow:0 4px 20px var(--pg)}50%{box-shadow:0 6px 32px var(--pg)}}
.order-submit.buy-btn{--pg:rgba(22,163,74,0.3);animation:pulse-glow 2s ease-in-out infinite}
.order-submit.sell-btn{--pg:rgba(220,38,38,0.3);animation:pulse-glow 2s ease-in-out infinite}
.trading-orders{background:#1a1a2e;border:1px solid #2a2a4e;border-radius:12px;padding:18px 22px}
.trading-orders table{width:100%;border-collapse:collapse;font-size:12px}
.trading-orders th{text-align:left;padding:8px 10px;border-bottom:2px solid #2a2a4e;font-size:10px;font-weight:700;color:#555;text-transform:uppercase;letter-spacing:0.06em;font-family:'Noto Sans Mono',monospace}
.trading-orders td{padding:8px 10px;border-bottom:1px solid #1f1f35;color:#bbb}
.trading-orders tr:hover td{background:rgba(255,255,255,0.02)}
.trading-orders .ord-buy{color:#4ade80;font-weight:800}.trading-orders .ord-sell{color:#f87171;font-weight:800}
.trading-orders .ord-status{font-size:10px;padding:3px 10px;border-radius:12px;font-weight:700}
.ord-filled{background:rgba(22,163,74,0.15);color:#4ade80}.ord-canceled{background:rgba(255,255,255,0.05);color:#666}.ord-new{background:rgba(37,99,235,0.15);color:#60a5fa}.ord-partial{background:rgba(245,158,11,0.15);color:#fbbf24}
.paper-warning{background:rgba(251,191,36,0.08);border:1px solid rgba(251,191,36,0.2);border-radius:10px;padding:12px 18px;font-size:12px;color:#fbbf24;margin-bottom:16px;display:flex;align-items:center;gap:8px}
.live-warning{background:rgba(220,38,38,0.08);border:1px solid rgba(220,38,38,0.2);border-radius:10px;padding:12px 18px;font-size:12px;color:#f87171;margin-bottom:16px;display:flex;align-items:center;gap:8px;font-weight:700}
.ds-toast{position:fixed;bottom:80px;left:50%;transform:translateX(-50%);padding:14px 28px;border-radius:12px;font-size:13px;font-weight:700;color:white;z-index:200;opacity:0;transition:opacity .3s;pointer-events:none;font-family:'Noto Sans Mono',monospace}
.ds-toast.show{opacity:1}.ds-toast.success{background:#16a34a;box-shadow:0 4px 20px rgba(22,163,74,0.4)}.ds-toast.error{background:#dc2626;box-shadow:0 4px 20px rgba(220,38,38,0.4)}
@media print{
  .condo-nav,.search-area,.action-bar,.recent-pills,.trading-order,.order-tabs{display:none!important}
  body{background:white;font-size:11px}
  .report{max-width:100%;padding:0}
  .report-header{page-break-after:avoid}
  .section{page-break-inside:avoid}
  .ai-block,.network-wrap,.scatter-wrap,.chart-wrap,.fin-card{box-shadow:none;border:1px solid #ddd}
  .comp-row{border:1px solid #ddd}
  canvas{max-height:200px}
}
</style>
</head>
<body>
''' + navbar_html('dossier', 'lang-sel', '_setLang(this.value)') + '''
<div class="search-area" id="search-area">
  <h1>Build Dossier</h1>
  <p>Enter a company name, domain, or ticker symbol for a comprehensive research report.</p>
  <div class="search-box">
    <span class="icon"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#999" stroke-width="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg></span>
    <input type="text" id="dossier-input" placeholder="Build dossier on..." autocomplete="off">
    <div class="dd" id="dossier-dd"></div>
  </div>
  <div class="recent-pills" id="recent-pills"></div>
</div>
<div class="loading" id="loading" style="display:none">
  <div class="spin"></div>
  <div>Building dossier... gathering directory, financial, and AI analysis data.</div>
</div>
<div class="report" id="report" style="display:none"></div>
<div class="action-bar hidden" id="action-bar">
  <button class="act-btn primary" onclick="printReport()">Print Report</button>
  <button class="act-btn" onclick="exportText()">Export Text</button>
  <button class="act-btn" onclick="saveToProfile()">Save to Profile</button>
  <a class="act-btn" id="act-compare" href="/compare" style="display:none">Open in Compare</a>
  <a class="act-btn" id="act-terminal" href="/terminal" style="display:none">Open in Terminal</a>
  <a class="act-btn" id="act-xray" href="/xray" style="display:none">Open in X-Ray</a>
</div>
<script>
function _gc(){var m=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return m?m[1]:null;}
var _ck=_gc();
var LANG=_ck||localStorage.getItem('condo-lang')||(navigator.language.startsWith('ja')?'ja':navigator.language.startsWith('zh')?'zh':navigator.language.startsWith('fr')?'fr':navigator.language.startsWith('it')?'it':navigator.language.startsWith('de')?'de':'en');
if(_ck)localStorage.setItem('condo-lang',_ck);
document.getElementById('lang-sel').value=LANG;
function _setLang(l){document.cookie='condo-lang='+l+';path=/;max-age=31536000';localStorage.setItem('condo-lang',l);location.reload();}
var _catsData={};
function _catName(slug){if(!slug)return '';var cat=_catsData[slug];if(cat){var s=cat['slug_'+LANG];if(s)return s;}return slug.replace(/_/g,' ').replace(/-/g,' ');}
var allSites=[],dossierData=null;
var PALETTE=['#4f46e5','#dc2626','#16a34a','#d97706','#7c3aed','#db2777','#0d9488','#ea580c','#6366f1','#f59e0b'];
function esc(s){var d=document.createElement('div');d.textContent=s;return d.innerHTML;}

(async function(){
  var [dirR,catR]=await Promise.all([fetch('/api/directory'),fetch('/api/categories')]);
  var dirD=await dirR.json();allSites=dirD.directory||dirD||[];
  _catsData=await catR.json();
  var params=new URLSearchParams(location.search);
  var q=params.get('q');
  if(q){document.getElementById('dossier-input').value=q;buildDossier(q);}
  renderRecent();
})();

function getRecent(){try{return JSON.parse(localStorage.getItem('condo-dossier-recent')||'[]');}catch(e){return [];}}
function addRecent(q){var r=getRecent().filter(function(x){return x!==q;});r.unshift(q);if(r.length>8)r=r.slice(0,8);localStorage.setItem('condo-dossier-recent',JSON.stringify(r));renderRecent();}
function renderRecent(){
  var el=document.getElementById('recent-pills'),r=getRecent();
  if(!r.length){el.innerHTML='';return;}
  el.innerHTML=r.map(function(q){return '<button class="recent-pill" onclick="buildDossier(this.textContent)">'+esc(q)+'</button>';}).join('');
}

var dInput=document.getElementById('dossier-input');
var dDD=document.getElementById('dossier-dd');
var debTimer=null;
dInput.addEventListener('input',function(){
  clearTimeout(debTimer);var q=this.value.trim().toLowerCase();
  if(!q||q.length<2){dDD.classList.remove('open');return;}
  debTimer=setTimeout(function(){
    var items=[];
    allSites.forEach(function(s){
      if(s.hostname.toLowerCase().indexOf(q)>=0||(s.title||'').toLowerCase().indexOf(q)>=0)
        items.push({type:'site',label:s.title||s.hostname,sub:s.hostname,value:s.hostname});
    });
    items.push({type:'ticker',label:q.toUpperCase(),sub:'Search as ticker symbol',value:q.toUpperCase()});
    items=items.slice(0,10);
    dDD.innerHTML=items.map(function(it){
      return '<div class="dd-item" data-val="'+esc(it.value)+'"><span class="dd-badge '+it.type+'">'+it.type.toUpperCase()+'</span><div><div class="dd-title">'+esc(it.label)+'</div><div class="dd-sub">'+esc(it.sub)+'</div></div></div>';
    }).join('');
    dDD.classList.add('open');
    dDD.querySelectorAll('.dd-item').forEach(function(el){
      el.addEventListener('click',function(){dInput.value=this.dataset.val;dDD.classList.remove('open');buildDossier(this.dataset.val);});
    });
  },200);
});
dInput.addEventListener('keydown',function(e){
  if(e.key==='Enter'){e.preventDefault();dDD.classList.remove('open');if(this.value.trim())buildDossier(this.value.trim());}
  if(e.key==='Escape')dDD.classList.remove('open');
});
document.addEventListener('click',function(e){if(!document.querySelector('.search-box').contains(e.target))dDD.classList.remove('open');});

async function buildDossier(query){
  document.getElementById('search-area').style.display='none';
  document.getElementById('loading').style.display='block';
  document.getElementById('report').style.display='none';
  document.getElementById('action-bar').classList.add('hidden');
  try{
    var resp=await fetch('/api/dossier/build',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({query:query})});
    var data=await resp.json();
    if(data.error){document.getElementById('loading').style.display='none';document.getElementById('search-area').style.display='block';alert('Could not build dossier: '+data.error);return;}
    dossierData=data;addRecent(query);
    history.replaceState(null,'','/dossier?q='+encodeURIComponent(query));
    renderReport(data);
  }catch(err){document.getElementById('loading').style.display='none';document.getElementById('search-area').style.display='block';alert('Error: '+err.message);}
}

function renderReport(data){
  document.getElementById('loading').style.display='none';
  var el=document.getElementById('report');el.style.display='block';
  document.getElementById('action-bar').classList.remove('hidden');
  var site=data.site,fin=data.finance,comps=data.competitors||[],kws=data.keywords||{},ai=data.ai_analysis||'',net=data.network||{nodes:[],edges:[]},chart=data.chart;
  var title=site?(site.title||site.hostname):(fin?(fin.name||fin.symbol):data.query);
  var subtitle=site?site.hostname:(fin?fin.symbol+' - '+(fin.exchange||''):'');
  var rating=site?site.rating:0;
  var rc=rating>=7?'badge-green':rating>=4?'badge-yellow':'badge-red';
  var sn=0,html='';

  html+='<div class="report-header"><h1>'+esc(title)+'</h1>';
  if(subtitle)html+='<div class="subtitle">'+esc(subtitle)+'</div>';
  html+='<div class="meta">';
  if(site)html+='<span class="badge badge-dark">In .condo Directory</span><span class="badge badge-rating '+rc+'">'+rating.toFixed(1)+'</span>';
  else html+='<span class="badge badge-gray">Not in Directory</span>';
  if(fin)html+='<span class="badge badge-blue">'+esc(fin.symbol||'')+' &middot; '+esc(fin.exchange||'')+'</span>';
  html+='<span class="badge badge-gray" style="font-size:10px;font-weight:500">'+new Date(data.generated).toLocaleString()+'</span>';
  html+='</div></div>';

  if(site){
    sn++;html+='<div class="section"><div class="section-title"><span class="num">0'+sn+'</span> Company Overview</div>';
    var cats=site.categories||[],catSc=site.cat_scores||{};
    if(cats.length){
      html+='<div style="margin-bottom:12px;font-size:11px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:0.05em">Category Membership</div>';
      var sortC=cats.slice().sort(function(a,b){return (catSc[b]||0)-(catSc[a]||0);});
      sortC.forEach(function(cat,i){var v=catSc[cat]||0;html+='<div class="cat-bar-row"><div class="cat-bar-label">'+esc(_catName(cat))+'</div><div class="cat-bar-track"><div class="cat-bar-fill" style="width:'+v*10+'%;background:'+PALETTE[i%PALETTE.length]+'"></div></div><div class="cat-bar-val">'+v.toFixed(1)+'</div></div>';});
      html+='<div style="margin-top:12px;font-size:12px;color:#888">Primary sector: <strong style="color:#1e1e1e">'+esc(_catName(sortC[0]))+'</strong></div>';
    }
    html+='<div style="margin-top:8px;font-size:12px;color:#888">Pages: <strong>'+(site.pages||1)+'</strong> &middot; Keywords: <strong>'+(site.keywords||[]).length+'</strong></div></div>';
  }

  if(fin){
    sn++;html+='<div class="section"><div class="section-title"><span class="num">0'+sn+'</span> Financial Profile</div><div class="fin-grid">';
    var chg=fin.change||0,cp=fin.changePct||0,cc=chg>0?'fin-up':chg<0?'fin-down':'fin-flat',sgn=chg>0?'+':'';
    html+='<div class="fin-card"><div style="font-size:12px;font-weight:700;color:#888;margin-bottom:6px">'+esc(fin.symbol||'')+' &middot; '+esc(fin.currency||'USD')+'</div>';
    html+='<div><span class="fin-price">'+Number(fin.price||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2})+'</span>';
    html+='<span class="fin-change '+cc+'">'+sgn+chg.toFixed(2)+' ('+sgn+cp.toFixed(2)+'%)</span></div></div>';
    html+='<div class="fin-card">';
    [['Market Cap',fin.marketCap],['Volume',fin.volume],['52W High',fin.high52],['52W Low',fin.low52],['Open',fin.open],['Prev Close',fin.previousClose]].forEach(function(m){
      if(m[1]!=null){var v=typeof m[1]==='number'?Number(m[1]).toLocaleString():m[1];html+='<div class="fin-metric"><span class="label">'+m[0]+'</span><span class="value">'+v+'</span></div>';}
    });
    html+='</div></div>';
    if(chart&&chart.timestamps&&chart.timestamps.length)html+='<div class="chart-wrap"><canvas id="price-chart"></canvas></div>';
    html+='<div style="margin-top:10px;text-align:right"><a href="/terminal" style="font-size:12px;color:#4f46e5;text-decoration:none;font-weight:600">Open in Terminal &rarr;</a></div></div>';
  }

  // Trading Dashboard section placeholder — filled async
  if(fin){
    sn++;
    html+='<div class="section" id="trading-section"><div class="section-title"><span class="num">0'+sn+'</span> Trading Dashboard</div><div id="trading-content"><div style="text-align:center;padding:20px;color:#bbb;font-size:12px">Loading trading status...</div></div></div>';
  }

  if(comps.length){
    sn++;html+='<div class="section"><div class="section-title"><span class="num">0'+sn+'</span> Competitive Landscape</div>';
    comps.slice(0,5).forEach(function(c,i){
      var cr=c.rating>=7?'#16a34a':c.rating>=4?'#b45309':'#888';
      html+='<div class="comp-row"><div class="comp-rank">'+(i+1)+'</div><div class="comp-info"><div class="comp-name">'+esc(c.title||c.hostname)+'</div><div class="comp-host">'+esc(c.hostname)+' &middot; '+c.shared_categories.map(function(x){return esc(_catName(x));}).join(', ')+'</div></div>';
      html+='<div style="width:60px"><div class="comp-sim-bar"><div class="comp-sim-fill" style="width:'+c.similarity+'%"></div></div></div><div class="comp-sim-val">'+c.similarity+'%</div><div class="comp-rating" style="color:'+cr+'">'+c.rating.toFixed(1)+'</div></div>';
    });
    if(site&&comps.length>=2){var ch2=[site.hostname].concat(comps.slice(0,3).map(function(c){return c.hostname;}));html+='<div style="margin-top:10px;text-align:right"><a href="/compare?hosts='+ch2.join(',')+'" style="font-size:12px;color:#4f46e5;text-decoration:none;font-weight:600">Compare with top competitors &rarr;</a></div>';}
    html+='<div class="scatter-wrap"><canvas id="scatter-canvas"></canvas></div></div>';
  }

  var kwE=Object.entries(kws);
  if(kwE.length){
    sn++;html+='<div class="section"><div class="section-title"><span class="num">0'+sn+'</span> Keyword DNA</div>';
    html+='<div style="margin-bottom:12px;font-size:12px;color:#888"><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#dcfce7;margin-right:4px;vertical-align:middle"></span> Unique <span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#dbeafe;margin-right:4px;margin-left:12px;vertical-align:middle"></span> Shared</div>';
    html+='<div class="kw-grid">';
    kwE.sort(function(a,b){return (b[1].strength||0)-(a[1].strength||0);});
    kwE.forEach(function(e){var kw=e[0],info=e[1],cls=info.unique?'kw-unique':info.shared_by>0?'kw-shared':'kw-weak',th='';if(LANG!=='en'&&info['trans_'+LANG])th=' ('+info['trans_'+LANG]+')';html+='<span class="kw-tag '+cls+'" title="Strength: '+info.strength+', Shared: '+info.shared_by+'">'+esc(kw)+esc(th)+'</span>';});
    html+='</div>';
    html+='<div style="margin-top:16px;margin-bottom:8px;font-size:11px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:0.05em">Keyword Strength</div>';
    var topK=kwE.filter(function(e){return e[1].strength>0;}).slice(0,15);
    var mxS=Math.max.apply(null,topK.map(function(e){return e[1].strength;}).concat([1]));
    topK.forEach(function(e){html+='<div class="kw-strength-row"><div class="kw-strength-word">'+esc(e[0])+'</div><div class="kw-strength-bar"><div class="kw-strength-fill" style="width:'+(e[1].strength/mxS*100)+'%"></div></div><div class="kw-strength-val">'+e[1].strength+'</div></div>';});
    if(comps.length){
      html+='<div style="margin-top:20px;margin-bottom:8px;font-size:11px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:0.05em">Keyword Overlap</div>';
      var uK=kwE.filter(function(e){return e[1].unique;}).map(function(e){return e[0];}),sK=kwE.filter(function(e){return !e[1].unique&&e[1].shared_by>0;}).map(function(e){return e[0];});
      html+='<div style="display:flex;gap:20px;flex-wrap:wrap"><div style="flex:1;min-width:200px"><div style="font-size:11px;font-weight:700;color:#16a34a;margin-bottom:6px">UNIQUE ('+uK.length+')</div><div class="kw-grid">'+uK.slice(0,20).map(function(k){return '<span class="kw-tag kw-unique">'+esc(k)+'</span>';}).join('')+'</div></div>';
      html+='<div style="flex:1;min-width:200px"><div style="font-size:11px;font-weight:700;color:#2563eb;margin-bottom:6px">SHARED ('+sK.length+')</div><div class="kw-grid">'+sK.slice(0,20).map(function(k){return '<span class="kw-tag kw-shared">'+esc(k)+'</span>';}).join('')+'</div></div></div>';
    }
    html+='</div>';
  }

  if(ai){sn++;html+='<div class="section"><div class="section-title"><span class="num">0'+sn+'</span> AI Analysis</div><div class="ai-block">'+renderMd(ai)+'</div></div>';}
  if(net.nodes.length>1){sn++;html+='<div class="section"><div class="section-title"><span class="num">0'+sn+'</span> Directory Network</div><div class="network-wrap"><canvas id="network-canvas"></canvas></div></div>';}

  el.innerHTML=html;
  if(site){var cL=document.getElementById('act-compare');cL.href='/compare?hosts='+site.hostname;cL.style.display='inline-flex';var xL=document.getElementById('act-xray');xL.href='/xray?url='+encodeURIComponent(site.url||site.hostname);xL.style.display='inline-flex';}
  if(fin)document.getElementById('act-terminal').style.display='inline-flex';
  requestAnimationFrame(function(){
    if(chart&&chart.timestamps&&chart.timestamps.length)drawChart(chart);
    if(comps.length&&site)drawScatter(site,comps);
    if(net.nodes.length>1)drawNet(net);
  });
  if(fin)_initTrading();
}

function renderMd(md){
  var h=esc(md);
  h=h.replace(/^## (.+)$/gm,'<h2>$1</h2>');
  h=h.replace(/^### (.+)$/gm,'<h3>$1</h3>');
  h=h.replace(/\\*\\*(.+?)\\*\\*/g,'<strong>$1</strong>');
  h=h.replace(/^[-*] (.+)$/gm,'<li>$1</li>');
  var parts=h.split('\\n\\n');
  return parts.map(function(p){
    p=p.trim();if(!p)return '';
    if(p.indexOf('<h2>')===0||p.indexOf('<h3>')===0)return p;
    if(p.indexOf('<li>')>=0){
      var items=p.match(/<li>.*?<\\/li>/g);
      return items?'<ul>'+items.join('')+'</ul>':p;
    }
    return '<p>'+p+'</p>';
  }).join('');
}

function drawChart(chart){
  var canvas=document.getElementById('price-chart');if(!canvas)return;
  var W=canvas.parentElement.clientWidth-32,H=180;
  canvas.width=W*2;canvas.height=H*2;canvas.style.width=W+'px';canvas.style.height=H+'px';
  var ctx=canvas.getContext('2d');ctx.scale(2,2);
  var prices=chart.closes||chart.prices||[],ts=chart.timestamps||[];if(!prices.length)return;
  var mn=Math.min.apply(null,prices),mx=Math.max.apply(null,prices),rg=mx-mn||1;
  var pad={t:20,r:60,b:30,l:10},cw=W-pad.l-pad.r,ch=H-pad.t-pad.b;
  ctx.strokeStyle='#f0f0f0';ctx.lineWidth=0.5;
  for(var g=0;g<5;g++){var gy=pad.t+ch*g/4;ctx.beginPath();ctx.moveTo(pad.l,gy);ctx.lineTo(W-pad.r,gy);ctx.stroke();ctx.fillStyle='#bbb';ctx.font='9px Noto Sans';ctx.textAlign='right';ctx.fillText((mx-rg*g/4).toFixed(2),W-pad.r+35,gy+3);}
  var up=prices[prices.length-1]>=prices[0],lc=up?'#16a34a':'#dc2626';
  ctx.beginPath();ctx.strokeStyle=lc;ctx.lineWidth=1.5;
  prices.forEach(function(v,i){var x=pad.l+i/(prices.length-1)*cw,y=pad.t+(mx-v)/rg*ch;if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);});
  ctx.stroke();ctx.lineTo(pad.l+cw,pad.t+ch);ctx.lineTo(pad.l,pad.t+ch);ctx.closePath();
  ctx.fillStyle=up?'rgba(22,163,74,0.06)':'rgba(220,38,38,0.06)';ctx.fill();
  ctx.fillStyle='#bbb';ctx.font='9px Noto Sans';ctx.textAlign='center';
  [0,Math.floor(prices.length/2),prices.length-1].forEach(function(i){if(ts[i]){var d=new Date(ts[i]*1000);ctx.fillText((d.getMonth()+1)+'/'+d.getDate(),pad.l+i/(prices.length-1)*cw,H-pad.b+14);}});
}

function drawScatter(site,comps){
  var canvas=document.getElementById('scatter-canvas');if(!canvas)return;
  var W=canvas.parentElement.clientWidth-32,H=280;
  canvas.width=W*2;canvas.height=H*2;canvas.style.width=W+'px';canvas.style.height=H+'px';
  var ctx=canvas.getContext('2d');ctx.scale(2,2);
  var all=[{h:site.hostname,r:site.rating||0,k:(site.keywords||[]).length,pr:true}];
  comps.forEach(function(c){all.push({h:c.hostname,r:c.rating||0,k:(c.keywords||[]).length,pr:false});});
  var maxK=Math.max.apply(null,all.map(function(a){return a.k;}).concat([1]));
  var pad={t:30,r:30,b:40,l:50},cw=W-pad.l-pad.r,ch=H-pad.t-pad.b;
  ctx.strokeStyle='#ddd';ctx.lineWidth=0.5;ctx.beginPath();ctx.moveTo(pad.l,pad.t);ctx.lineTo(pad.l,H-pad.b);ctx.lineTo(W-pad.r,H-pad.b);ctx.stroke();
  ctx.fillStyle='#888';ctx.font='10px Noto Sans';ctx.textAlign='center';ctx.fillText('Rating',W/2,H-6);
  ctx.save();ctx.translate(12,H/2);ctx.rotate(-Math.PI/2);ctx.fillText('Keywords',0,0);ctx.restore();
  ctx.fillStyle='#bbb';ctx.font='9px Noto Sans';ctx.textAlign='center';
  for(var t=0;t<=10;t+=2){var tx=pad.l+t/10*cw;ctx.fillText(t,tx,H-pad.b+14);ctx.beginPath();ctx.strokeStyle='#f0f0f0';ctx.moveTo(tx,pad.t);ctx.lineTo(tx,H-pad.b);ctx.stroke();}
  all.forEach(function(a,i){
    var x=pad.l+a.r/10*cw,y=H-pad.b-a.k/maxK*ch,sz=a.pr?8:5,col=a.pr?'#1e1e1e':PALETTE[i%PALETTE.length];
    ctx.beginPath();ctx.arc(x,y,sz,0,Math.PI*2);ctx.fillStyle=col;ctx.fill();
    if(a.pr){ctx.strokeStyle='white';ctx.lineWidth=2;ctx.stroke();}
    ctx.fillStyle='#555';ctx.font=(a.pr?'bold ':'')+'9px Noto Sans';ctx.textAlign='left';
    ctx.fillText(a.h.length>20?a.h.substring(0,18)+'..':a.h,x+sz+4,y+3);
  });
}

function drawNet(net){
  var canvas=document.getElementById('network-canvas');if(!canvas)return;
  var W=canvas.parentElement.clientWidth-32,H=340;
  canvas.width=W*2;canvas.height=H*2;canvas.style.width=W+'px';canvas.style.height=H+'px';
  var ctx=canvas.getContext('2d');ctx.scale(2,2);
  var nodes=net.nodes||[],edges=net.edges||[];if(!nodes.length)return;
  var cx=W/2,cy=H/2,pos={};
  var pri=nodes.find(function(n){return n.primary;});
  if(pri)pos[pri.id]={x:cx,y:cy};
  var oth=nodes.filter(function(n){return !n.primary;}),rad=Math.min(W,H)*0.35;
  oth.forEach(function(n,i){var a=i/oth.length*Math.PI*2-Math.PI/2;pos[n.id]={x:cx+Math.cos(a)*rad,y:cy+Math.sin(a)*rad};});
  edges.forEach(function(e){
    var s=pos[e.source],t=pos[e.target];if(!s||!t)return;
    ctx.beginPath();ctx.moveTo(s.x,s.y);ctx.lineTo(t.x,t.y);
    ctx.strokeStyle='rgba(79,70,229,'+Math.min(0.5,0.1+e.shared_keywords*0.05)+')';
    ctx.lineWidth=Math.max(0.5,Math.min(3,e.shared_keywords*0.3));ctx.stroke();
    if(e.shared_categories.length){var mx2=(s.x+t.x)/2,my2=(s.y+t.y)/2;ctx.fillStyle='rgba(100,100,100,0.5)';ctx.font='8px Noto Sans';ctx.textAlign='center';ctx.fillText(e.shared_categories.map(function(c){return _catName(c);}).join(', ').substring(0,30),mx2,my2-4);}
  });
  nodes.forEach(function(n){
    var p=pos[n.id];if(!p)return;
    var r=n.primary?16:Math.max(6,Math.min(14,n.rating*1.2)),col=n.primary?'#1e1e1e':PALETTE[nodes.indexOf(n)%PALETTE.length];
    ctx.beginPath();ctx.arc(p.x,p.y,r,0,Math.PI*2);ctx.fillStyle=col;ctx.fill();
    if(n.primary){ctx.strokeStyle='white';ctx.lineWidth=3;ctx.stroke();}
    ctx.fillStyle=n.primary?'#1e1e1e':'#555';ctx.font=(n.primary?'bold 11':'10')+'px Noto Sans';ctx.textAlign='center';
    var lb=n.title||n.id;if(lb.length>22)lb=lb.substring(0,20)+'..';ctx.fillText(lb,p.x,p.y+r+12);
    ctx.fillStyle='rgba(255,255,255,0.9)';ctx.font='bold 8px Noto Sans Mono';ctx.textAlign='center';ctx.fillText(n.rating.toFixed(1),p.x,p.y+3);
  });
}

function printReport(){window.print();}
function exportText(){
  if(!dossierData)return;var d=dossierData,lines=['DOSSIER: '+(d.site?d.site.title||d.site.hostname:d.finance?d.finance.name:d.query),''];
  if(d.site)lines.push('=== COMPANY OVERVIEW ===','Domain: '+d.site.hostname,'Rating: '+d.site.rating+'/10','Categories: '+(d.site.categories||[]).join(', '),'Keywords: '+(d.site.keywords||[]).join(', '),'');
  if(d.finance)lines.push('=== FINANCIAL PROFILE ===','Symbol: '+d.finance.symbol,'Price: '+d.finance.price+' '+d.finance.currency,'Change: '+d.finance.change+' ('+d.finance.changePct+'%)','Market Cap: '+(d.finance.marketCap||'N/A'),'');
  if(d.competitors&&d.competitors.length){lines.push('=== COMPETITORS ===');d.competitors.forEach(function(c,i){lines.push((i+1)+'. '+c.hostname+' ('+c.similarity+'%, rating '+c.rating+')');});lines.push('');}
  if(d.ai_analysis)lines.push('=== AI ANALYSIS ===',d.ai_analysis,'');
  lines.push('Generated: '+d.generated);
  var t=lines.join('\\n');
  navigator.clipboard.writeText(t).then(function(){alert('Copied to clipboard');}).catch(function(){var ta=document.createElement('textarea');ta.value=t;document.body.appendChild(ta);ta.select();document.execCommand('copy');document.body.removeChild(ta);alert('Copied');});
}
function saveToProfile(){
  if(!dossierData)return;var saved=[];try{saved=JSON.parse(localStorage.getItem('condo-dossier-saved')||'[]');}catch(e){}
  var entry={query:dossierData.query,title:dossierData.site?dossierData.site.title:dossierData.finance?dossierData.finance.name:dossierData.query,saved_at:new Date().toISOString()};
  saved=saved.filter(function(s){return s.query!==entry.query;});saved.unshift(entry);if(saved.length>20)saved=saved.slice(0,20);
  localStorage.setItem('condo-dossier-saved',JSON.stringify(saved));alert('Saved to profile');
}

// ── Trading Dashboard ──────────────────────────────
var _tradingSide='buy';
function _fmtMoney(n){return Number(n).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
function _showToast(msg,type){
  var t=document.createElement('div');t.className='ds-toast '+type;t.textContent=msg;
  document.body.appendChild(t);
  requestAnimationFrame(function(){t.classList.add('show');});
  setTimeout(function(){t.classList.remove('show');setTimeout(function(){t.remove();},400);},3500);
}

async function _initTrading(){
  var tc=document.getElementById('trading-content');
  if(!tc)return;
  var sym=dossierData&&dossierData.finance?dossierData.finance.symbol:null;
  try{
    var resp=await fetch('/api/trading/status',{credentials:'include'});
    var status=await resp.json();
    if(status.error){tc.innerHTML='<div style="color:#999;font-size:12px;padding:10px">Trading module unavailable</div>';return;}
    // Find first connected broker
    var brokerName=null,brokerInfo=null;
    for(var bk in status){if(status[bk].connected){brokerName=bk;brokerInfo=status[bk];break;}}
    if(!brokerName){
      // Check if any are configured but not connected
      var anyConfigured=false;
      for(var bk2 in status){if(status[bk2].configured)anyConfigured=true;}
      if(anyConfigured){
        tc.innerHTML='<div style="text-align:center;padding:20px;color:#dc2626;font-size:13px">Broker configured but connection failed. Check your API keys.</div>';
      } else {
        _renderBrokerCards(tc);
      }
      return;
    }
    // Connected — render trading panel
    _renderTradingPanel(tc,brokerName,brokerInfo,sym);
  }catch(e){
    tc.innerHTML='<div style="color:#999;font-size:12px;padding:10px">Could not load trading status</div>';
  }
}

async function _connectAlpaca(){
  var key=document.getElementById('alp-key').value.trim();
  var secret=document.getElementById('alp-secret').value.trim();
  var base=document.getElementById('alp-mode').value;
  var st=document.getElementById('alp-status');
  if(!key||!secret){st.style.color='#f87171';st.textContent='Both API Key and Secret are required';return;}
  st.style.color='#4ade80';st.textContent='Connecting...';
  try{
    var resp=await fetch('/api/trading/configure',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({api_key:key,secret_key:secret,base_url:base,broker:'alpaca'})});
    var data=await resp.json();
    if(data.ok){
      st.style.color='#4ade80';st.textContent='Connected! Equity: $'+(data.account?data.account.equity:'--')+'. Reloading...';
      setTimeout(function(){location.reload();},2000);
    }else{
      st.style.color='#f87171';st.textContent=data.error||'Connection failed';
    }
  }catch(e){st.style.color='#f87171';st.textContent='Error: '+e.message;}
}
function _renderBrokerCards(el){
  el.innerHTML='<div style="text-align:center;padding:30px;background:#0f0f1e;border-radius:16px;border:1px solid #2a2a4e;">'
    +'<p style="color:#666;margin-bottom:20px;font-family:monospace;font-size:12px;text-transform:uppercase;letter-spacing:0.08em;">Connect a trading account</p>'
    +'<div style="display:flex;gap:16px;justify-content:center;flex-wrap:wrap;">'
    +'<div class="broker-card" style="--bc:#16a34a;--bs:rgba(22,163,74,0.2);" onclick="document.getElementById(&apos;alp-setup&apos;).style.display=document.getElementById(&apos;alp-setup&apos;).style.display===&apos;block&apos;?&apos;none&apos;:&apos;block&apos;"><span class="bc-icon">.alp</span><strong>Alpaca</strong><span>US Stocks &amp; Crypto</span><span class="badge paper-badge">Paper Trading</span><span style="font-size:11px;color:#4ade80;margin-top:4px;font-weight:600;">Setup Guide</span></div>'
    +'<div class="broker-card" style="--bc:#2563eb;--bs:rgba(37,99,235,0.2);"><span class="bc-icon">.ibk</span><strong>Interactive Brokers</strong><span>Global Markets</span><span class="badge coming-soon">Coming Soon</span></div>'
    +'<div class="broker-card" style="--bc:#ef4444;--bs:rgba(239,68,68,0.2);"><span class="bc-icon">.sbi</span><strong>SBI Securities</strong><span>Japanese Stocks (TSE)</span><span class="badge coming-soon">Coming Soon</span></div>'
    +'</div>'
    +'<div id="alp-setup" style="display:none;text-align:left;margin-top:20px;background:#12122a;border:1px solid #2a2a4e;border-radius:12px;padding:24px;max-width:520px;margin-left:auto;margin-right:auto;">'
    +'<div style="font-family:monospace;font-size:12px;font-weight:800;color:#4ade80;text-transform:uppercase;letter-spacing:0.06em;margin-bottom:14px;">Alpaca Setup</div>'
    +'<div style="font-size:13px;color:#bbb;line-height:1.6;margin-bottom:16px;">'
    +'<span style="color:#4ade80;font-weight:700;">1.</span> Create a free account at <a href="https://alpaca.markets" target="_blank" style="color:#4ade80;">alpaca.markets</a><br>'
    +'<span style="color:#4ade80;font-weight:700;">2.</span> Dashboard &rarr; API Keys &rarr; Generate<br>'
    +'<span style="color:#4ade80;font-weight:700;">3.</span> Paste your keys below:</div>'
    +'<div style="display:flex;flex-direction:column;gap:10px;">'
    +'<input id="alp-key" type="text" placeholder="API Key ID" style="background:#0a0a1a;border:1px solid #2a2a4e;border-radius:8px;padding:10px 14px;color:#e0e0e0;font-family:monospace;font-size:13px;outline:none;width:100%;box-sizing:border-box;" spellcheck="false">'
    +'<input id="alp-secret" type="password" placeholder="Secret Key" style="background:#0a0a1a;border:1px solid #2a2a4e;border-radius:8px;padding:10px 14px;color:#e0e0e0;font-family:monospace;font-size:13px;outline:none;width:100%;box-sizing:border-box;" spellcheck="false">'
    +'<select id="alp-mode" style="background:#0a0a1a;border:1px solid #2a2a4e;border-radius:8px;padding:10px 14px;color:#e0e0e0;font-family:monospace;font-size:13px;outline:none;width:100%;box-sizing:border-box;"><option value="https://paper-api.alpaca.markets">Paper Trading (virtual money)</option><option value="https://api.alpaca.markets">Live Trading (real money)</option></select>'
    +'<button onclick="_connectAlpaca()" style="background:#16a34a;color:white;border:none;border-radius:8px;padding:12px;font-family:monospace;font-size:13px;font-weight:800;cursor:pointer;text-transform:uppercase;letter-spacing:0.06em;transition:all .2s;width:100%;" onmouseover="this.style.background=&apos;#15803d&apos;" onmouseout="this.style.background=&apos;#16a34a&apos;">Connect Alpaca</button>'
    +'<div id="alp-status" style="font-size:12px;color:#666;text-align:center;min-height:20px;"></div>'
    +'</div></div>'
    +'</div>';
}

async function _renderTradingPanel(el,brokerName,info,sym){
  var isPaper=info.paper;
  var acct=info.account;
  // Update section title
  var stEl=el.parentElement.querySelector('.section-title');
  if(stEl){
    var numSpan=stEl.querySelector('.num');
    var numHtml=numSpan?numSpan.outerHTML:'';
    stEl.innerHTML=numHtml+' Trading &mdash; '+esc(brokerName.charAt(0).toUpperCase()+brokerName.slice(1))+' <span class="badge '+(isPaper?'badge-green':'badge-red')+'" style="font-size:10px;vertical-align:middle;margin-left:6px">'+(isPaper?'PAPER':'LIVE')+'</span>';
  }
  var h='';
  // Warning banner
  if(isPaper){
    h+='<div class="paper-warning"><span style="font-family:monospace;font-weight:900;font-size:14px;">[!]</span> Paper trading mode &mdash; no real money involved</div>';
  } else {
    h+='<div class="live-warning"><span style="font-family:monospace;font-weight:900;font-size:14px;">[!!]</span> LIVE TRADING &mdash; Orders will use real money</div>';
  }
  // Account summary
  h+='<div class="trading-account">';
  h+='<div class="ta-stat"><span>Equity</span><strong>$'+_fmtMoney(acct.equity)+'</strong></div>';
  h+='<div class="ta-stat"><span>Buying Power</span><strong>$'+_fmtMoney(acct.buying_power)+'</strong></div>';
  h+='<div class="ta-stat"><span>Cash</span><strong>$'+_fmtMoney(acct.cash)+'</strong></div>';
  h+='</div>';
  // Position for this ticker
  h+='<div class="trading-position" id="ds-position" style="display:none"></div>';
  // Order form (only if we have a symbol)
  if(sym){
    h+='<div class="trading-order">';
    h+='<div style="font-size:12px;font-weight:700;color:#888;margin-bottom:8px">Quick Order &mdash; '+esc(sym)+'</div>';
    h+='<div class="order-tabs"><button class="active" data-side="buy" onclick="_setSide(&apos;buy&apos;)">Buy</button><button data-side="sell" onclick="_setSide(&apos;sell&apos;)">Sell</button></div>';
    h+='<div class="order-form">';
    h+='<label>Quantity</label><input type="number" id="ds-order-qty" value="1" min="1">';
    h+='<label>Type</label><select id="ds-order-type" onchange="_toggleLimit()"><option value="market">Market</option><option value="limit">Limit</option></select>';
    h+='<div id="ds-limit-row" style="display:none"><label>Limit Price</label><input type="number" id="ds-order-limit" step="0.01"></div>';
    h+='<button class="order-submit buy-btn" id="ds-order-btn" onclick="_placeOrder(&apos;'+esc(sym)+'&apos;)">Buy '+esc(sym)+'</button>';
    h+='</div></div>';
  }
  // Recent orders
  h+='<div class="trading-orders" id="ds-orders"><div style="color:#bbb;font-size:12px;padding:8px">Loading orders...</div></div>';
  el.innerHTML=h;
  // Fetch position and orders
  if(sym) _fetchPosition(sym);
  _fetchOrders(sym);
}

function _setSide(side){
  _tradingSide=side;
  var tabs=document.querySelectorAll('.order-tabs button');
  tabs.forEach(function(b){b.classList.toggle('active',b.dataset.side===side);});
  var btn=document.getElementById('ds-order-btn');
  if(btn){
    var sym=dossierData&&dossierData.finance?dossierData.finance.symbol:'';
    btn.textContent=(side==='buy'?'Buy ':'Sell ')+sym;
    btn.className='order-submit '+(side==='buy'?'buy-btn':'sell-btn');
  }
}

function _toggleLimit(){
  var sel=document.getElementById('ds-order-type');
  var row=document.getElementById('ds-limit-row');
  if(sel&&row) row.style.display=sel.value==='limit'?'block':'none';
}

async function _fetchPosition(sym){
  var el=document.getElementById('ds-position');if(!el)return;
  try{
    var resp=await fetch('/api/trading/positions?symbol='+encodeURIComponent(sym),{credentials:'include'});
    var pos=await resp.json();
    if(pos.error||!pos.qty){el.style.display='none';return;}
    var qty=parseFloat(pos.qty)||0;
    var avg=parseFloat(pos.avg_entry_price)||0;
    var cur=parseFloat(pos.current_price)||0;
    var mv=parseFloat(pos.market_value)||0;
    var pnl=parseFloat(pos.unrealized_pl)||0;
    var pnlPct=parseFloat(pos.unrealized_plpc)||0;
    var pnlClass=pnl>=0?'tp-pnl-up':'tp-pnl-down';
    var sgn=pnl>=0?'+':'';
    el.style.display='block';
    el.innerHTML='<div style="font-size:11px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:8px">Current Position &mdash; '+esc(sym)+'</div>'
      +'<div class="tp-row"><span class="tp-label">Quantity</span><span class="tp-val">'+qty+'</span></div>'
      +'<div class="tp-row"><span class="tp-label">Avg Entry</span><span class="tp-val">$'+_fmtMoney(avg)+'</span></div>'
      +'<div class="tp-row"><span class="tp-label">Current Price</span><span class="tp-val">$'+_fmtMoney(cur)+'</span></div>'
      +'<div class="tp-row"><span class="tp-label">Market Value</span><span class="tp-val">$'+_fmtMoney(mv)+'</span></div>'
      +'<div class="tp-row"><span class="tp-label">Unrealized P&amp;L</span><span class="tp-val '+pnlClass+'">'+sgn+'$'+_fmtMoney(Math.abs(pnl))+' ('+sgn+(pnlPct*100).toFixed(2)+'%)</span></div>';
  }catch(e){el.style.display='none';}
}

async function _fetchOrders(sym){
  var el=document.getElementById('ds-orders');if(!el)return;
  try{
    var resp=await fetch('/api/trading/orders?status=all&limit=20',{credentials:'include'});
    var orders=await resp.json();
    if(!Array.isArray(orders)||!orders.length){el.innerHTML='<div style="color:#bbb;font-size:12px;padding:8px">No recent orders</div>';return;}
    // Filter to this symbol if available, else show all
    var filtered=sym?orders.filter(function(o){return o.symbol===sym;}):orders;
    if(!filtered.length) filtered=orders.slice(0,10);
    else filtered=filtered.slice(0,10);
    var h='<div style="font-size:11px;font-weight:700;color:#888;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:8px">Recent Orders'+(sym?' &mdash; '+esc(sym):'')+'</div>';
    h+='<table><thead><tr><th>Symbol</th><th>Side</th><th>Qty</th><th>Type</th><th>Price</th><th>Status</th><th>Time</th><th></th></tr></thead><tbody>';
    filtered.forEach(function(o){
      var sc=o.side==='buy'?'ord-buy':'ord-sell';
      var st=o.status||'unknown';
      var stc=st==='filled'?'ord-filled':st==='canceled'||st==='cancelled'?'ord-canceled':st==='new'||st==='accepted'?'ord-new':'ord-partial';
      var price=o.filled_avg_price||o.limit_price||'--';
      var dt=o.submitted_at?new Date(o.submitted_at).toLocaleString():'--';
      h+='<tr><td><strong>'+esc(o.symbol||'')+'</strong></td><td class="'+sc+'">'+esc((o.side||'').toUpperCase())+'</td><td>'+esc(o.qty||'0')+'</td><td>'+esc(o.type||'')+'</td><td>'+(price!=='--'?'$'+_fmtMoney(price):price)+'</td><td><span class="ord-status '+stc+'">'+esc(st.toUpperCase())+'</span></td><td style="font-size:10px;color:#888">'+esc(dt)+'</td>';
      if(st==='new'||st==='accepted'||st==='pending_new'){
        h+='<td><button style="font-size:10px;padding:3px 8px;border:1px solid #ddd;border-radius:4px;background:white;cursor:pointer;font-family:inherit" onclick="_cancelOrder(&apos;'+esc(o.id)+'&apos;)">Cancel</button></td>';
      } else {
        h+='<td></td>';
      }
      h+='</tr>';
    });
    h+='</tbody></table>';
    el.innerHTML=h;
  }catch(e){el.innerHTML='<div style="color:#999;font-size:12px;padding:8px">Could not load orders</div>';}
}

async function _placeOrder(sym){
  var qty=parseInt(document.getElementById('ds-order-qty').value)||0;
  var type=document.getElementById('ds-order-type').value;
  var limitPrice=null;
  if(type==='limit'){limitPrice=parseFloat(document.getElementById('ds-order-limit').value)||null;if(!limitPrice){alert('Limit price is required for limit orders');return;}}
  if(qty<=0){alert('Quantity must be at least 1');return;}
  var side=_tradingSide;
  var isPaper=document.querySelector('.paper-warning')!==null;
  var msg=side.toUpperCase()+' '+qty+' '+sym+' ('+type+(limitPrice?' @ $'+_fmtMoney(limitPrice):' at market price')+')'+(isPaper?'\\n\\n[Paper Trading]':'\\n\\n*** REAL MONEY - THIS WILL EXECUTE A LIVE TRADE ***');
  if(!confirm('Confirm order:\\n\\n'+msg))return;
  var btn=document.getElementById('ds-order-btn');
  if(btn){btn.disabled=true;btn.textContent='Placing order...';}
  try{
    var resp=await fetch('/api/trading/place-order',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({symbol:sym,qty:qty,side:side,type:type,limit_price:limitPrice})});
    var result=await resp.json();
    if(result.error){_showToast('Order failed: '+result.error,'error');}
    else{_showToast(side.toUpperCase()+' '+qty+' '+sym+' — '+(result.status||'submitted'),'success');_fetchPosition(sym);_fetchOrders(sym);}
  }catch(e){_showToast('Order failed: '+e.message,'error');}
  if(btn){btn.disabled=false;_setSide(_tradingSide);}
}

async function _cancelOrder(orderId){
  if(!confirm('Cancel this order?'))return;
  try{
    var resp=await fetch('/api/trading/cancel-order',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({order_id:orderId})});
    var result=await resp.json();
    if(result.error){_showToast('Cancel failed: '+result.error,'error');}
    else{_showToast('Order cancelled','success');var sym=dossierData&&dossierData.finance?dossierData.finance.symbol:null;_fetchOrders(sym);}
  }catch(e){_showToast('Cancel failed: '+e.message,'error');}
}
</script>
</body>
</html>'''
