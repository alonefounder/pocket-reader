#!/usr/bin/env python3
"""Pocket Reader - a personal reading agent that lives on a Fly.io Sprite.
Send it any URL: it fetches the page, extracts clean readable text, builds
a TL;DR and reading notes, saves them to GitHub through a Sprites connector
(the credential never enters the Sprite), and keeps a searchable library."""
import json, re, time, html, subprocess, urllib.request, urllib.parse, os
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

NOTES_DIR = Path(__file__).resolve().parent / "notes"; NOTES_DIR.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (compatible; PocketReader/1.0; +https://fly.io/sprites)"}
SKIP = {"script","style","nav","header","footer","noscript","svg","form","aside","iframe"}
BLOCK = {"p","div","section","article","li","h1","h2","h3","h4","h5","h6","td","blockquote","pre"}

class Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title=""; self.text=[]; self.links=[]; self._skip=0; self._buf=[]
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag in SKIP: self._skip+=1
        if tag=="a" and a.get("href"): self.links.append((a.get("href","").strip(), ""))
        if tag in BLOCK: self._flush()
    def handle_endtag(self, tag):
        if tag in SKIP and self._skip: self._skip-=1
        if tag in BLOCK: self._flush()
        if tag=="title": self.title=html.unescape(" ".join(self._buf).strip())[:300]; self._buf=[]
    def handle_data(self, data):
        if not self._skip: self._buf.append(data)
    def _flush(self):
        t=" ".join("".join(self._buf).split())
        if t: self.text.append(t)
        self._buf=[]

def fetch(url):
    req=urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        ctype=r.headers.get("Content-Type","")
        raw=r.read(2_500_000)
        final=r.geturl()
    if "html" not in ctype and "xml" not in ctype and "text" not in ctype:
        return final, "Binary or non-HTML content: %s (%d KB)" % (ctype, len(raw)//1024), [], ""
    ex=Extractor(); 
    try: ex.feed(raw.decode("utf-8","replace"))
    except Exception: pass
    ex._flush()
    text="\n".join(ex.text)
    return final, text, ex.links, ex.title

STOP=set("the a an and or of to in is are was were be been it its this that these those for on at as with by from not no but if then than so such can could will would shall should may might must do does did done have has had you your we our they their he she his her i me my mine us them there here what which who whom whose when where why how all any some each every most more much many few both either neither own same very just also only into over under about after before between during through against without within".split())
def sentences(text): return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text) if 40 < len(s.strip()) < 400]
def tldr(text, n=5):
    s=sentences(text)
    if len(s)<=n: return s
    freq={}
    for w in re.findall(r"[a-zA-Z']{3,}", text.lower()): 
        if w not in STOP: freq[w]=freq.get(w,0)+1
    def sc(sent):
        ws=[w for w in re.findall(r"[a-zA-Z']{3,}", sent.lower()) if w not in STOP]
        return sum(freq.get(w,0) for w in ws)/ (len(ws) or 1)
    top=sorted(range(len(s)), key=lambda i: -sc(s[i]))[:n]
    return [s[i] for i in sorted(top)]

def slugify(u):
    p=urllib.parse.urlparse(u)
    base=(p.netloc+re.sub(r"[^a-zA-Z0-9]+","-",p.path))[:60].strip("-") or "page"
    return base+"-"+str(int(time.time()))[-6:]

def llm_gateway():
    """Find the flyrouter-llm connector's gateway via sprite-env (inside the sprite only)."""
    try:
        out = subprocess.run(["/.sprite/bin/sprite-env", "connectors", "find", "flyrouter"],
                             capture_output=True, text=True, timeout=8).stdout
        j = json.loads(out)
        return j["connector"]["gateway_base_url"]
    except Exception:
        return None


def llm_tldr(title, text, max_chars=6000):
    """Best-effort LLM summary via the Sprites gateway (OpenAI-compatible). Returns None on any failure."""
    gw = llm_gateway()
    if not gw or not text:
        return None
    body = text[:max_chars]
    payload = {"model": os.environ.get("SPRITE_LLM_MODEL", "deepseek-v4.1-flash-1214-free"),
               "messages": [
                   {"role": "system", "content": "You compress articles for a UPSC aspirant. 4-6 tight bullet points, plain words, key facts and numbers kept. No preamble."},
                   {"role": "user", "content": "Title: " + (title or "") + "\n\n" + body}],
               "max_tokens": 300, "temperature": 0.2}
    try:
        r = requests.post(gw + "/chat/completions", json=payload, timeout=25)
        r.raise_for_status()
        choice = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
        return choice.strip() or None
    except Exception as e:
        log("llm_tldr failed: %r" % e)
        return None


def github_gateway():
    try:
        out=subprocess.run(["/.sprite/bin/sprite-env","connectors","find","github","--json"],
                           capture_output=True, text=True, timeout=20)
        d=json.loads(out.stdout or "{}")
        if d.get("match")=="connected" and d.get("connector",{}).get("gateway_base_url"):
            return d["connector"]["gateway_base_url"]
    except Exception: pass
    return None

def gh_put(gw, path, content):
    import base64
    body=json.dumps({"message":"Pocket Reader note","content":base64.b64encode(content.encode()).decode(),"branch":"main"}).encode()
    req=urllib.request.Request(gw+path, data=body, headers={"Content-Type":"application/json","Accept":"application/vnd.github+json"}, method="PUT")
    with urllib.request.urlopen(req, timeout=25) as r: return r.status, json.loads(r.read().decode()).get("content",{}).get("html_url","saved")

REPO="alonefounder/reader-notes"

def do_read(url):
    final, text, links, title = fetch(url)
    t=tldr(text)
    wordcount=len(re.findall(r"\S+", text))
    md = "# %s\n\n*%s*\n\n**TL;DR**\n\n%s\n\n## Full text\n\n%s\n\n## Links (%d)\n\n%s" % (
        title or final, final, "\n".join("- "+s for s in t) or "(none)",
        text[:12000], len(links),
        "\n".join("[%s](%s)"%(l[:80],l) for l,_ in links[:40]))
    md += "\n\n---\nRead by Pocket Reader on a Fly.io Sprite at %s" % time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    return {"url":final,"title":title,"tldr":t,"words":wordcount,"links":len(links),"markdown":md}

def save_note(md, url):
    slug=slugify(url)+".md"; local=NOTES_DIR/slug; local.write_text(md)
    gw=github_gateway(); gh="not connected"
    if gw:
        try: gh="saved: "+gh_put(gw,"/repos/%s/contents/notes/%s"%(REPO,urllib.parse.quote(slug)),md)[1]
        except Exception as e: gh="github error: %s"%e
    return {"file":slug,"github":gh,"gateway":bool(gw)}

def search_notes(q):
    res=[]
    for f in sorted(NOTES_DIR.glob("*.md"), key=lambda p:p.stat().st_mtime, reverse=True):
        t=f.read_text()
        if q.lower() in t.lower():
            i=t.lower().find(q.lower()); res.append({"file":f.name,"excerpt":t[max(0,i-120):i+240]})
    return res[:10]

class H(BaseHTTPRequestHandler):
    def _send(self, code, ctype, body):
        self.send_response(code); self.send_header("Content-Type",ctype); 
        self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path=="/": self._send(200,"text/html; charset=utf-8",INDEX.encode())
        elif self.path=="/api/health": self._send(200,"application/json",json.dumps({"ok":True,"sprite":"tg-reader","gateway":bool(github_gateway())}).encode())
        elif self.path.startswith("/api/notes"): self._send(200,"application/json",json.dumps([f.name for f in NOTES_DIR.glob("*.md")][::-1][:50]).encode())
        else: self._send(404,"text/plain",b"not found")
    def do_POST(self):
        n=int(self.headers.get("Content-Length","0")); data=json.loads(self.rfile.read(n) or b"{}")
        try:
            if self.path=="/api/read": out=do_read(data.get("url",""))
            elif self.path=="/api/save": out=save_note(data.get("markdown",""), data.get("url",""))
            elif self.path=="/api/search": out={"results":search_notes(data.get("q",""))}
            else: out={"error":"unknown endpoint"}
            self._send(200,"application/json",json.dumps(out).encode())
        except Exception as e: self._send(500,"application/json",json.dumps({"error":str(e)}).encode())
    def log_message(self,*a): pass

INDEX = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Pocket Reader</title><style>
:root{--bg:#0e1116;--panel:#161b22;--line:#2b3340;--fg:#e6edf3;--dim:#8b96a5;--acc:#7c3aed}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 ui-sans-serif,system-ui,'Segoe UI',Roboto,sans-serif;display:flex;justify-content:center;min-height:100vh}
#app{width:min(760px,100%);padding:20px 16px 90px}
h1{font-size:22px;margin:8px 0 2px}.sub{color:var(--dim);font-size:13px;margin-bottom:16px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:12px}
.row{display:flex;gap:8px}input{flex:1;background:#0b0f14;border:1px solid var(--line);color:var(--fg);border-radius:8px;padding:10px 12px;font-size:14px}
input:focus{outline:1px solid var(--acc)}button{background:var(--acc);border:0;color:#fff;border-radius:8px;padding:10px 16px;font-weight:600;cursor:pointer}
button.ghost{background:transparent;border:1px solid var(--line);color:var(--dim)}
button:hover{filter:brightness(1.1)}#log{white-space:pre-wrap;font-size:14px}
.msg{margin:10px 0;padding:10px 12px;border-radius:10px;border:1px solid var(--line)}
.msg.me{background:#1a2332;text-align:right}pre{white-space:pre-wrap;word-break:break-word;font:14px/1.5 ui-monospace,monospace}
a{color:#a78bfa}small{color:var(--dim)}
</style></head><body><div id=app>
<h1>&#128218; Pocket Reader</h1><div class=sub>a personal reading agent on a Fly.io Sprite &mdash; send a link, get clean text, a TL;DR and saved notes. No browser needed.</div>
<div class=card><div class=row><input id=url placeholder="https://any-article-or-page..."><button onclick=read()>Read</button></div>
<div class=row style=margin-top:8px><input id=q placeholder="search your saved notes..."><button class=ghost onclick=search()>Search</button></div></div>
<div id=log></div>
<div class=card style="position:fixed;bottom:0;left:50%;transform:translateX(-50%);width:min(760px,100%);margin:0;border-radius:12px 12px 0 0">
<div class=row><input id=say placeholder="read https://... / search notes for ..."><button onclick=go()>Send</button></div></div></div>
<script>
function add(html,me){const d=document.createElement('div');d.className='msg'+(me?' me':'');d.innerHTML=html;log.appendChild(d);log.scrollTop=log.scrollHeight}
function esc(s){const e=document.createElement('div');e.textContent=s;return e.innerHTML}
async function api(p,body){const r=await fetch(p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return r.json()}
async function read(){const u=url.value.trim();if(!u)return;add('reading '+esc(u)+'&hellip;',1);url.value='';const r=await api('/api/read',{url:u});
if(r.error){add('<b>error:</b> '+esc(r.error));return}
add('<b>'+esc(r.title||r.url)+'</b><br><small>'+r.words+' words &middot; '+r.links+' links &middot; '+esc(r.url)+'</small><hr><b>TL;DR</b><br>'+r.tldr.map(esc).map(s=>'&bull; '+s).join('<br>')+'<hr><details><summary>full text</summary><pre>'+esc(r.markdown)+'</pre></details><br><button onclick=saveNow(\\''+encodeURIComponent(r.url)+'\\',this)>&#128190; save to notes (GitHub via Sprites connector)</button>');
}
async function saveNow(u,btn){btn.textContent='saving...';const md=btn.closest('.msg').querySelector('pre').textContent;const r=await api('/api/save',{url:decodeURIComponent(u),markdown:md});
btn.textContent=r.github.startsWith('saved')?'&#128190; saved to GitHub':'&#128190; saved locally ('+esc(r.github)+')';}
async function search(){const q=q.value.trim();if(!q)return;const r=await api('/api/search',{q});
add(r.results.length?r.results.map(x=>'<b>'+esc(x.file)+'</b><br><small>'+esc(x.excerpt)+'&hellip;</small>').join('<hr>'):'no notes matched &ldquo;'+esc(q)+'&rdquo;');q.value=''}
async function go(){const s=say.value.trim();say.value='';if(!s)return;add(esc(s),1);
const m=s.match(/https?:\\S+/);if(m){url.value=m[0];return read()}if(/search|find/i.test(s)){const qm=s.replace(/.*(?:search|find)\\s*(?:notes\\s*)?(?:for\\s*)?/i,'');q.value=qm;return search()}add('send me a URL to read, or &ldquo;search notes for ...&rdquo;')}
</script></body></html>"""

if __name__=="__main__":
    print("Pocket Reader on :8080", flush=True)
    ThreadingHTTPServer(("0.0.0.0",8080),H).serve_forever()
