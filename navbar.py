"""Shared navigation bar for .condo web directory pages."""


def navbar_css():
    """Return the standard nav bar CSS block (without <style> tags)."""
    return '''
/* ── Standard Nav Bar ── */
.condo-nav{background:#fff;padding:10px 20px;display:flex;align-items:center;height:auto;gap:8px;position:sticky;top:0;z-index:100;font-family:Inter,'Noto Sans',system-ui,sans-serif;flex-wrap:wrap;border-bottom:1px solid #eee}
.condo-nav .cn-logo{font-family:'Noto Sans Mono',Consolas,monospace;font-size:22px;font-weight:900;color:#171717;letter-spacing:-0.04em;text-decoration:none;margin-right:6px;flex-shrink:0}
.condo-nav .cn-links{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.condo-nav .cn-pill{
  display:inline-flex;align-items:center;gap:6px;
  color:var(--c);background:var(--bg);
  padding:7px 16px;border-radius:20px;
  text-decoration:none;font-size:12px;font-weight:600;
  transition:transform 0.2s,box-shadow 0.2s;
  border:none;white-space:nowrap;
}
.condo-nav .cn-pill:visited{color:var(--c)}
.condo-nav .cn-pill:hover{transform:translateY(-2px) scale(1.04);box-shadow:0 4px 16px rgba(0,0,0,0.2)}
.condo-nav .cn-pill.cn-active{box-shadow:0 2px 8px rgba(0,0,0,0.2)}
.condo-nav .cn-pill.cn-active:hover{transform:translateY(-2px) scale(1.04);box-shadow:0 4px 16px rgba(0,0,0,0.25)}
/* Queue badge */
.condo-nav .cn-pill{position:relative}
.cn-queue-badge{position:absolute;top:-6px;right:-6px;min-width:16px;height:16px;border-radius:8px;background:#ef4444;color:#fff;font-size:9px;font-weight:800;display:flex;align-items:center;justify-content:center;padding:0 4px;font-family:'Noto Sans Mono',monospace;animation:cnBadgePop .4s ease;pointer-events:none}
@keyframes cnBadgePop{0%{transform:scale(0)}50%{transform:scale(1.4)}100%{transform:scale(1)}}
/* Pill received animation */
.cn-pill.cn-received{animation:cnReceive .6s ease}
@keyframes cnReceive{0%{transform:scale(1)}15%{transform:scale(1.15) translateY(-3px)}30%{transform:scale(0.95)}50%{transform:scale(1.05)}100%{transform:scale(1)}}
.condo-nav .cn-spacer{flex:1;min-width:4px}
.condo-nav .cn-right{display:flex;align-items:center;gap:6px;flex-shrink:0}

/* Dot menu */
.condo-nav .cn-dot-menu{position:relative;display:inline-block}
.condo-nav .cn-dot-btn{background:#f3f3f3;border:1px solid #ddd;color:#555;width:28px;height:28px;border-radius:50%;cursor:pointer;font-size:14px;font-weight:900;letter-spacing:2px;line-height:1;display:flex;align-items:center;justify-content:center;transition:all .15s}
.condo-nav .cn-dot-btn:hover{color:#171717;border-color:#171717}
.condo-nav .cn-dot-drop{display:none;position:absolute;right:0;top:calc(100% + 6px);background:#fff;border:1px solid #e0e0e0;border-radius:10px;min-width:160px;padding:6px 0;z-index:199;box-shadow:0 8px 24px rgba(0,0,0,0.12)}
.condo-nav .cn-dot-menu.open .cn-dot-drop{display:block;animation:cnDropIn .15s ease}
@keyframes cnDropIn{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:translateY(0)}}
.condo-nav .cn-dot-drop a{display:block;padding:8px 14px;color:#555;font-size:12px;text-decoration:none;transition:background .1s}
.condo-nav .cn-dot-drop a:hover{background:#f5f5f5;color:#171717}

/* Language selector */
.condo-nav .cn-lang-sel{background:#f3f3f3;border:1px solid #ddd;border-radius:14px;color:#555;cursor:pointer;font-size:11px;padding:5px 10px;appearance:auto;font-weight:600;transition:border-color .15s;font-family:'Noto Sans Mono',monospace}
.condo-nav .cn-lang-sel:hover{border-color:#171717}
.condo-nav .cn-lang-sel option{color:#000;background:#fff}

@media(max-width:900px){
  .condo-nav{padding:6px 10px;gap:4px}
  .condo-nav .cn-links{gap:4px}
  .condo-nav .cn-pill{padding:5px 10px;font-size:10px}
}
'''


def navbar_html(active, lang_sel_id, lang_onchange, extra_right=''):
    """Return the standard nav bar HTML."""
    links = [
        ('search',   '.search',   '/search',   '--c:#fff;--bg:#2563eb'),
        ('terminal', '.terminal', '/terminal',  '--c:#fff;--bg:#ff8c00'),
        ('news',     '.news',     '/news',      '--c:#fff;--bg:#059669'),
        ('heatmap',  '.heatmap',  '/heatmap',   '--c:#fff;--bg:#ef4444'),
        ('compare',  '.compare',  '/compare',   '--c:#fff;--bg:#7c3aed'),
        ('orbit',    '.orbit',    '/orbit',     '--c:#fff;--bg:#171717'),
        ('xray',     '.xray',     '/xray',      '--c:#fff;--bg:#0891b2'),
        ('watchdog', '.watcher', '/watchdog',  '--c:#fff;--bg:#ea580c'),
        ('dossier',  '.dossier',  '/dossier',   '--c:#fff;--bg:#6366f1'),
        ('dispatch', '.dispatch', '/dispatch',  '--c:#fff;--bg:#db2777'),
        ('mesh',     '.mesh',     '/mesh',      '--c:#fff;--bg:#0d9488'),
    ]

    link_html = ''
    for slug, label, href, colors in links:
        cls = ' cn-active' if slug == active else ''
        link_html += f'<a href="{href}" class="cn-pill{cls}" style="{colors}">{label}</a>'

    dot_menu_id = f'cn-dot-{active}'

    return f'''<nav class="condo-nav" id="condo-nav">
  <a href="/" class="cn-logo">.condo</a>
  <div class="cn-links">
    {link_html}
  </div>
  <div class="cn-spacer"></div>
  <div class="cn-right">
    {extra_right}
    <div class="cn-dot-menu" id="{dot_menu_id}">
      <button class="cn-dot-btn" onclick="this.parentElement.classList.toggle('open')" title="More">&#x2026;</button>
      <div class="cn-dot-drop">
        <a href="/profile" data-i18n="nav_profile">Profile</a>
        <a href="/topology" data-i18n="nav_topology">Network Topology</a>
        <a href="/docs" data-i18n="nav_docs">Docs</a>
        <a href="/admin" data-i18n="nav_admin">Admin</a>
      </div>
    </div>
    <select class="cn-lang-sel" id="{lang_sel_id}" onchange="{lang_onchange}">
      <option value="en">EN</option>
      <option value="ja">JA</option>
      <option value="zh">ZH</option>
      <option value="fr">FR</option>
      <option value="it">IT</option>
      <option value="de">DE</option>
      <option value="ko">KO</option>
      <option value="es">ES</option>
    </select>
  </div>
</nav>
<script>
(function(){{
  var m=document.getElementById("{dot_menu_id}");
  document.addEventListener("click",function(e){{if(m&&!m.contains(e.target))m.classList.remove("open")}});
  var _navLocCache=null;
  function _navGetLang(){{var c=document.cookie.match(/(?:^|; )condo-lang=([^;]*)/);return c?c[1]:(localStorage.getItem("condo-lang")||"en")}}
  function _navTranslate(){{
    var lang=_navGetLang();
    if(!_navLocCache)return;
    var t=_navLocCache[lang]||_navLocCache["en"]||{{}};
    document.querySelectorAll(".condo-nav [data-i18n]").forEach(function(el){{
      var k=el.getAttribute("data-i18n");if(t[k])el.textContent=t[k];
    }});
  }}
  fetch("/api/locales").then(function(r){{return r.json()}}).then(function(d){{_navLocCache=d;_navTranslate()}}).catch(function(){{}});
  // Queue system: send sites to xray/watchdog from other pages
  function _navUpdateBadges(){{
    var targets=["xray","watchdog","dossier","terminal"];
    targets.forEach(function(t){{
      var q=JSON.parse(localStorage.getItem("condo-queue-"+t)||"[]");
      var pill=document.querySelector('.cn-pill[href="/'+t+'"]');
      if(!pill)return;
      var old=pill.querySelector(".cn-queue-badge");
      if(old)old.remove();
      if(q.length>0){{
        var b=document.createElement("span");
        b.className="cn-queue-badge";
        b.textContent=q.length;
        pill.appendChild(b);
      }}
    }});
  }}
  window._navSendTo=function(target,url,title){{
    var key="condo-queue-"+target;
    var q=JSON.parse(localStorage.getItem(key)||"[]");
    if(q.some(function(s){{return s.url===url}}))return;
    q.push({{url:url,title:title||url}});
    localStorage.setItem(key,JSON.stringify(q));
    _navUpdateBadges();
    // Animate the target pill
    var pill=document.querySelector('.cn-pill[href="/'+target+'"]');
    if(pill){{pill.classList.remove("cn-received");void pill.offsetWidth;pill.classList.add("cn-received");}}
  }};
  window._navGetQueue=function(target){{return JSON.parse(localStorage.getItem("condo-queue-"+target)||"[]")}};
  window._navClearQueue=function(target){{localStorage.removeItem("condo-queue-"+target);_navUpdateBadges()}};
  _navUpdateBadges();
  window._navTranslate=_navTranslate;
  window._navLocCache=_navLocCache;
  var sel=document.getElementById("{lang_sel_id}");
  if(sel){{sel.addEventListener("change",function(){{setTimeout(_navTranslate,100)}})}}
}})()</script>
'''


def navbar_full(active, lang_sel_id, lang_onchange, extra_right=''):
    """Return CSS (in <style> tags) + HTML for the nav bar."""
    return f'<style>{navbar_css()}</style>\n{navbar_html(active, lang_sel_id, lang_onchange, extra_right)}'
