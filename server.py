from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path
import json,time,secrets,threading,os,io,qrcode
ROOT=Path(__file__).resolve().parent
Q=json.loads((ROOT/'questions.json').read_text()); rooms={}; lock=threading.RLock(); duration=10000
now=lambda:int(time.time()*1000)
def state(r,pid=None,host=False):
 j=r['round']; left=max(0,r['end']-now()) if j>=0 else 0; phase='lobby' if j<0 else 'question' if left else 'reveal'; votes=r['votes'].get(j,{})
 leaders=[]
 for p,name in r['players'].items():
  good=[v[p] for k,v in r['votes'].items() if (k!=j or phase=='reveal') and p in v and v[p][0]==Q[k]['correct']]
  leaders.append({'id':p,'name':name,'score':len(good),'speed':sum(x[1] for x in good)})
 leaders.sort(key=lambda x:(-x['score'],x['speed'],x['name'].casefold()))
 out=dict(round=j,remaining=left,phase=phase,count=len(r['players']),submitted=len(votes))
 if j>=0:
  q=Q[j];out['question']={k:q[k] for k in ['title','prompt','code','choices']}
  if phase=='reveal':out.update(correct=q['correct'],why=q['why'],tally=[sum(v[0]==k for v in votes.values()) for k in range(len(q['choices']))])
 if host:out['leaders']=[{'name':x['name'],'score':x['score']} for x in leaders]
 if pid:
  n=next((i for i,x in enumerate(leaders) if x['id']==pid),None);out.update(myScore=leaders[n]['score'] if n is not None else 0,rank=n+1 if n is not None else None,myAnswer=votes.get(pid,[None])[0])
 return out
class H(BaseHTTPRequestHandler):
 def send(self,x,status=200,typ='application/json'):
  if isinstance(x,dict):x=json.dumps(x,ensure_ascii=False).encode()
  self.send_response(status);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(x)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(x)
 def do_GET(self):
  p=urlparse(self.path);a={k:v[0] for k,v in parse_qs(p.query).items()}
  if p.path in ('/','/join'):return self.send((ROOT/('index.html' if p.path=='/' else 'join.html')).read_bytes(),typ='text/html; charset=utf-8')
  with lock:
   r=rooms.get(a.get('code','').upper())
   if not r:return self.send({'error':'Room not found'},404)
   if p.path=='/qr':
    f=io.BytesIO();qrcode.make(r['join']).save(f,format='PNG');return self.send(f.getvalue(),typ='image/png')
   if p.path=='/api/state':
    host=secrets.compare_digest(str(a.get('host','')),r['host']);pid=a.get('player')
    if not host and pid not in r['players']:return self.send({'error':'Join first'},403)
    return self.send(state(r,pid,host))
  return self.send({'error':'Not found'},404)
 def do_POST(self):
  try:
   n=int(self.headers.get('Content-Length',0))
   if n>8192:return self.send({'error':'Too large'},413)
   a=json.loads(self.rfile.read(n) or b'{}')
   with lock:
    if self.path=='/api/room':
     for k in list(rooms):
      if now()-rooms[k]['created']>21600000:del rooms[k]
     if len(rooms)>=200:return self.send({'error':'Room limit'},429)
     code=secrets.token_hex(3).upper()
     while code in rooms:code=secrets.token_hex(3).upper()
     host=secrets.token_urlsafe(24);origin=os.getenv('PUBLIC_URL') or (self.headers.get('X-Forwarded-Proto','http')+'://'+self.headers.get('Host','localhost:8000'));join=origin.rstrip('/')+'/join?code='+code
     rooms[code]=dict(host=host,join=join,round=-1,end=0,players={},votes={},created=now());return self.send(dict(code=code,host=host,join=join,qr='/qr?code='+code))
    r=rooms.get(str(a.get('code','')).upper())
    if not r:return self.send({'error':'Room not found'},404)
    if self.path=='/api/join':
     name=' '.join(str(a.get('name','')).split())[:24]
     if not name:return self.send({'error':'Enter nickname'},400)
     if r['round']>=0:return self.send({'error':'Game already started'},409)
     if len(r['players'])>=200:return self.send({'error':'Room full'},409)
     if name.casefold() in [x.casefold() for x in r['players'].values()]:return self.send({'error':'Nickname taken'},409)
     pid=secrets.token_urlsafe(20);r['players'][pid]=name;return self.send({'player':pid})
    if self.path=='/api/start':
     if not secrets.compare_digest(str(a.get('host','')),r['host']):return self.send({'error':'Host only'},403)
     j=a.get('round')
     if type(j)!=int or not 0<=j<len(Q):return self.send({'error':'Invalid round'},400)
     if j==r['round']:return self.send(state(r,host=True))
     if j!=r['round']+1 or now()<r['end']:return self.send({'error':'Advance in order'},409)
     r['round']=j;r['end']=now()+duration;r['votes'][j]={};return self.send(state(r,host=True))
    if self.path=='/api/vote':
     pid=a.get('player');j=a.get('round');k=a.get('choice')
     if pid not in r['players']:return self.send({'error':'Join first'},403)
     if type(j)!=int or not 0<=j<len(Q) or j!=r['round'] or type(k)!=int or not 0<=k<len(Q[j]['choices']) or now()>=r['end']:return self.send({'error':'Voting closed'},409)
     if pid in r['votes'][j]:return self.send({'error':'Already voted'},409)
     r['votes'][j][pid]=(k,max(0,duration-(r['end']-now())));return self.send({'ok':True})
   return self.send({'error':'Not found'},404)
  except (ValueError,TypeError,KeyError):return self.send({'error':'Invalid request'},400)
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT',8000))),H).serve_forever()
