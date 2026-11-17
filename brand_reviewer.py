import base64, csv, io, json, html, mimetypes, posixpath, re, secrets, threading, webbrowser, zipfile
from pathlib import Path, PurePosixPath
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote

TOKEN=secrets.token_urlsafe(24)
FILES={}
MAX=150*1024*1024
SOURCE='https://aolcc-s3-assets.s3.amazonaws.com/assets/'
TARGET='https://aolcc-s3-assets.s3.amazonaws.com/pitmanAssets/assets/'
WORDS=dict(pair.split(':',1) for pair in ('color:colour colors:colours colored:coloured coloring:colouring behavior:behaviour behaviors:behaviours behavioral:behavioural center:centre centers:centres centered:centred organize:organise organized:organised organizing:organising organization:organisation organizations:organisations organizational:organisational recognize:recognise recognized:recognised recognizing:recognising customize:customise customized:customised customizing:customising analyze:analyse analyzed:analysed analyzing:analysing favorite:favourite favorites:favourites gray:grey catalog:catalogue catalogs:catalogues traveling:travelling traveled:travelled canceled:cancelled canceling:cancelling enrollment:enrolment enroll:enrol prioritize:prioritise prioritized:prioritised optimize:optimise optimized:optimised summarize:summarise summarized:summarised labor:labour neighbor:neighbour humor:humour honor:honour theater:theatre jewelry:jewellery modeling:modelling').split())
WORDS.update({'program':'programme — non-computing contexts only','practice':'practise — verb only','license':'licence — noun only','meter':'metre — length unit only'})
ATTR=re.compile(r"""([^\s=<>/]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")
SKIP={'script','style','code','pre','kbd','samp','textarea','template','noscript'}
VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}

def safe(name):
 name=name.replace('\\','/')
 p=PurePosixPath(name)
 if not name or name.startswith('/') or '..' in p.parts or ':' in p.parts[0]: raise ValueError('Unsafe path: '+name)
 return str(p)

def decode(b):
 return b.decode('utf-8-sig')

def key(u):
 p=urlsplit(u).path
 return p.split('/assets/',1)[-1] if '/assets/' in p else None

class Scan(HTMLParser):
 def __init__(self,text,name,config):
  super().__init__(convert_charrefs=False)
  self.text=text; self.name=name; self.c=config; self.stack=[]; self.changes=[]; self.warnings=[]; self.links=[]; self.refs={}
  self.lines=[0]+[m.end() for m in re.finditer('\n',text)]
  self.feed(text); self.close()
 def loc(self):
  line,col=self.getpos(); return self.lines[line-1]+col
 def add(self,start,end,new,kind,context):
  old=self.text[start:end]
  if old==new:return
  self.changes.append(dict(id=f'{kind}:{start}:{end}',start=start,end=end,old=old,new=new,kind=kind,context=context,line=self.text.count('\n',0,start)+1))
 def handle_starttag(self,tag,attrs):
  a=dict(attrs); raw=self.get_starttag_text(); off=self.loc()
  for m in ATTR.finditer(raw):
   attr=m[1].lower(); group=next(g for g in (2,3,4) if m[g] is not None); value=m[group]
   if attr in ('src','href','poster'): self.links.append(value)
   eligible=(tag=='link' and attr=='href' and 'stylesheet' in a.get('rel','').lower().split()) or (tag=='script' and attr=='src')
   if eligible:
    self.refs[(tag,key(value))]=value
    if value.startswith(self.c.get('source',SOURCE)) and (tag!='script' or self.c.get('scripts',False)):
     suffix=value[len(self.c.get('source',SOURCE)):]
     target=self.c.get('refs',{}).get(tag+'|'+str(key(value)),self.c.get('target',TARGET)+suffix)
     self.add(off+m.start(group),off+m.end(group),target,'branding',tag+' '+attr)
   if attr=='style' and re.search(r'(?:color|font-family)\s*:',value,re.I):
    self.warnings.append('Inline colour/font styling may override theme (line '+str(self.getpos()[0])+').')
  if tag=='img' and 'alt' not in a: self.warnings.append('Image has no alt attribute (line '+str(self.getpos()[0])+').')
  if tag not in VOID: self.stack.append(tag)
 def handle_startendtag(self,tag,attrs):
  self.handle_starttag(tag,attrs)
  if tag not in VOID and self.stack and self.stack[-1]==tag:self.stack.pop()
 def handle_endtag(self,tag):
  if tag in self.stack: del self.stack[len(self.stack)-1-self.stack[::-1].index(tag):]
 def handle_data(self,data):
  if any(t in SKIP for t in self.stack):return
  ignored=set(w.lower() for w in self.c.get('dictionary',[]))
  for m in re.finditer(r'\b[A-Za-z]+\b',data):
   word=m[0]; low=word.lower()
   if low in ignored or low not in WORDS:continue
   new=WORDS[low]
   if ' — ' not in new:
    if word.isupper():new=new.upper()
    elif word.istitle():new=new.capitalize()
   self.add(self.loc()+m.start(),self.loc()+m.end(),new,'spelling',re.sub(r'\s+',' ',data[max(0,m.start()-75):m.end()+75]).strip())

def scan_all(config):
 pages=[]
 for name,b in FILES.items():
  if Path(name).suffix.lower() not in ('.html','.htm'):continue
  try:text=decode(b)
  except UnicodeDecodeError:
   pages.append(dict(name=name,error='Non-UTF-8 HTML: copied unchanged; not scanned.',changes=[],warnings=[]));continue
  s=Scan(text,name,config)
  for link in s.links:
   u=urlsplit(link)
   if not u.path or u.scheme or u.netloc or link.startswith(('#','/')):continue
   resolved=posixpath.normpath(posixpath.join(posixpath.dirname(name),unquote(u.path)))
   if resolved not in FILES:s.warnings.append('Missing local resource: '+link)
  if config.get('source',SOURCE) in text:s.warnings.append('Source asset URLs found. Only supported stylesheet/script references are proposed for replacement; inspect other occurrences.')
  pages.append(dict(name=name,changes=s.changes,warnings=list(dict.fromkeys(s.warnings)),error=None))
 return pages

def apply(text,page,decisions,preview=False,approved=False):
 changes=[]
 for c in page['changes']:
  state=decisions.get(c['id'],'pending')
  eligible= state=='accept' or (preview and c['kind']=='branding' and state!='reject')
  if c['kind']=='spelling' and ' — ' in c['new'] and c['id']+'|override' not in decisions: eligible=False
  if eligible and (preview or approved):changes.append(c)
 for c in sorted(changes,key=lambda x:x['start'],reverse=True):
  replacement=c['new']
  if c['kind']=='spelling': replacement=html.escape(decisions.get(c['id']+'|override',c['new']),quote=False)
  text=text[:c['start']]+replacement+text[c['end']:]
 return text

def archive(config,pages,decisions,approved):
 result=dict(FILES); rows=[]
 for page in pages:
  name=page['name']; ds=decisions.get(name,{})
  if not page['error']:
   text=apply(decode(FILES[name]),page,ds,approved=approved.get(name,False))
   if text!=decode(FILES[name]): result[name]=(b'\xef\xbb\xbf' if FILES[name].startswith(b'\xef\xbb\xbf') else b'')+text.encode('utf-8')
  for c in page['changes']:
   rows.append(dict(file=name,kind=c['kind'],line=c['line'],original=c['old'],replacement=ds.get(c['id']+'|override',c['new']),decision=ds.get(c['id'],'pending'),exported=bool(approved.get(name) and ds.get(c['id'])=='accept'),context=c['context']))
 prefix='_brand_review'
 while any(n==prefix or n.startswith(prefix+'/') for n in result):prefix+='_' 
 buf=io.StringIO(newline='');fields=['file','kind','line','original','replacement','decision','exported','context']
 w=csv.DictWriter(buf,fieldnames=fields);w.writeheader()
 for row in rows:w.writerow({k:("'"+str(v) if str(v).startswith(('=','+','-','@')) else v) for k,v in row.items()})
 result[prefix+'/changes.csv']=buf.getvalue().encode('utf-8-sig')
 result[prefix+'/review.json']=json.dumps(dict(config=config,pages=pages,decisions=decisions,approved=approved,notes=['Unapproved pages retain original bytes.','Existing manifests are copied unchanged.','No browser, accessibility, hosted-resource or LMS certification is implied.']),indent=2).encode()
 output=io.BytesIO()
 with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
  for name,b in result.items():z.writestr(name,b)
 return output.getvalue()

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def send(self,data,kind='application/json',status=200):
  if kind=='application/json':kind='application/json; charset=utf-8'
  self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
 def do_GET(self):
  path=urlsplit(self.path).path
  if self.headers.get('Host') not in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'):
   return self.send(b'Forbidden','text/plain',403)
  if path=='/':
   html=Path(__file__).with_name('index.html').read_text(encoding='utf-8-sig').replace('__TOKEN__',TOKEN)
   return self.send(html.encode('utf-8'),'text/html; charset=utf-8')
  prefix='/asset/'+TOKEN+'/'
  if path.startswith(prefix):
   try:
    name=safe(unquote(path[len(prefix):]));data=FILES[name]
    kind=mimetypes.guess_type(name)[0] or 'application/octet-stream'
    self.send_response(200);self.send_header('Content-Type',kind)
    self.send_header('Content-Security-Policy',"sandbox allow-scripts; default-src * data: blob: 'unsafe-inline' 'unsafe-eval'; object-src 'none'")
    self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
   except Exception:self.send(b'Missing resource','text/plain',404)
   return
  self.send(b'Not found','text/plain',404)
 def do_POST(self):
  try:
   if self.headers.get('X-Tool-Token')!=TOKEN: return self.send(b'Forbidden','text/plain',403)
   size=int(self.headers.get('Content-Length','0'))
   if size>MAX*2:raise ValueError('Request too large (150 MB binary input limit).')
   d=json.loads(self.rfile.read(size)); route=self.path
   if route=='/import':
    incoming={}
    for item in d['files']:
     b=base64.b64decode(item['data'],validate=True);name=safe(item['name'])
     if name.lower().endswith('.zip'):
      with zipfile.ZipFile(io.BytesIO(b)) as z:
       if len(z.infolist())>20000 or sum(i.file_size for i in z.infolist())>MAX:raise ValueError('ZIP exceeds file count or expanded size limit.')
       for i in z.infolist():
        if i.is_dir():continue
        n=safe(i.filename)
        if n in incoming:raise ValueError('Duplicate path: '+n)
        incoming[n]=z.read(i)
     else:
      if name in incoming:raise ValueError('Duplicate path: '+name)
      incoming[name]=b
    if d.get('mode')=='assets':
     allowed={'.png','.jpg','.jpeg','.gif','.webp','.svg','.avif','.bmp','.ico','.tif','.tiff'}
     invalid=[n for n in incoming if Path(n).suffix.lower() not in allowed]
     if invalid:raise ValueError('The img folder must contain images only. Unsupported file: '+invalid[0])
     combined=dict(FILES);combined.update(incoming)
    else: combined=incoming
    if sum(map(len,combined.values()))>MAX:raise ValueError('Expanded input exceeds 150 MB.')
    FILES.clear();FILES.update(combined)
    return self.send(json.dumps({'files':list(FILES)}).encode())
   if route=='/reference':
    s=Scan(d['text'],'reference',{})
    return self.send(json.dumps({'refs':{tag+'|'+str(k):v for (tag,k),v in s.refs.items() if k}}).encode())
   if route=='/scan':return self.send(json.dumps(scan_all(d['config'])).encode())
   if route=='/preview':
    name=d['name'];text=decode(FILES[name]);pages=scan_all(d['config']);page=next(p for p in pages if p['name']==name)
    updated=apply(text,page,d.get('decisions',{}),preview=True)
    return self.send(json.dumps(dict(original=text,updated=updated)).encode())
   if route=='/export':
    pages=scan_all(d['config']);return self.send(archive(d['config'],pages,d['decisions'],d['approved']),'application/zip')
   if route=='/save':return self.send(json.dumps(dict(version=1,files=[dict(name=n,data=base64.b64encode(b).decode()) for n,b in FILES.items()],state=d)).encode())
   self.send(b'Unknown endpoint','text/plain',404)
  except Exception as e:self.send(json.dumps({'error':str(e)}).encode(),'application/json',400)

def main():
 server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
 url=f'http://127.0.0.1:{server.server_port}'
 print('HTML Brand Reviewer running at '+url+'\nKeep this window open. Press Ctrl+C to stop.')
 threading.Timer(0.5,lambda:webbrowser.open(url)).start()
 try:server.serve_forever()
 except KeyboardInterrupt:pass
 finally:server.server_close()
if __name__=='__main__':main()
