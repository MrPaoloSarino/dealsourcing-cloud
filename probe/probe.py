import sys,json,re,time
from datetime import datetime,timezone
sys.path[:0]=['bizben','baton','fcbb']
import scrape_bizben as bz, scrape_baton as bt, scrape_fcbb as fc
out=open('probe/result.txt','w')
def p(*a): print(*a,file=out,flush=True)
t=lambda v: datetime.fromtimestamp(int(v)/1000 if int(v)>1e11 else int(v),timezone.utc).strftime('%m-%d %H:%M') if v else None
def load(s):
    b=json.load(open(f'docs/data/{s}.json'));return {r[0]:r[9] for r in b['rows']},b['meta']['found']
p(datetime.now(timezone.utc))
H=('age','cache-control','x-vercel-cache','x-nextjs-cache','cf-cache-status','last-modified','etag','x-cache','date')
def hd(r): return {k:r.headers.get(k) for k in H if r.headers.get(k)}
s=bz.http.Session()
kb,fb=load('bizben'); idf=lambda x:x.rstrip('/').rsplit('-',1)[-1]
kbi={idf(k):v for k,v in kb.items()}; fbi={idf(k):v for k,v in fb.items()}
for st,n in [('california-state-ca',i) for i in range(1,9)]+[('texas-state-tx',1),('florida-state-fl',1)]:
    r=s.get(bz.BASE+st+(f'?page={n}' if n>1 else ''),headers=bz.HEADERS,timeout=30,**bz.IMPERSONATE)
    res,ic,pc=bz.parse_category_page(r.text)
    p('\nBIZBEN',st,n,r.status_code,len(r.text),hd(r),ic,pc)
    if res: p(' first upd',t(res[0].get('updatedAt')),'last upd',t(res[-1].get('updatedAt')))
    for i,x in enumerate(res):
        l=bz.listing_id(x)
        if l in fbi or l not in kbi: p('  pos',i,'created',t(x.get('createdAt')),'upd',t(x.get('updatedAt')),'stat',t(x.get('statusUpdatedAt')),x.get('postingType'),'found',fbi.get(l),(x.get('title')or'')[:45])
    time.sleep(3)
r=s.get(bz.SITEMAP,headers=bz.HEADERS,timeout=30,**bz.IMPERSONATE); p('\nbizben sitemap',hd(r),len(re.findall('<loc>',r.text)))
r=s.get(fc.SITEMAP,headers=fc.HEADERS,timeout=60,**fc.IMPERSONATE); p('\nfcbb sitemap',hd(r),len(r.text)); time.sleep(2)
r=s.get(bt.SITEMAP,headers=bt.HEADERS,timeout=60,**bt.IMPERSONATE); p('\nbaton sitemap',hd(r),len(r.text))
ka,fa=load('baton'); kai={k.split('/')[-1]:v for k,v in ka.items()}; fai={k.split('/')[-1]:v for k,v in fa.items()}
urls=re.findall(r'<loc>\s*([^<\s]+)\s*</loc>',r.text); p(' unknown',[u for u in urls if bt.LISTING_URL.search(u) and u.split('/')[-1] not in kai])
for u in ['','category/businesses-in-texas','category/businesses-in-illinois','category/businesses-in-florida']:
    time.sleep(3)
    r=s.get((bt.BASE+u).rstrip('/'),headers=bt.HEADERS,timeout=40,**bt.IMPERSONATE); rows,tot=bt.state_page_rows(r.text,1)
    p('\nBATON',u,r.status_code,len(r.text),hd(r),len(rows),tot)
    for x in rows: i=x['url'].split('/')[-1]; p('  ',kai.get(i),fai.get(i),x['status'],x['title'][:50])
    c=bt.context(r.text).get('state',{}).get('loaderData',{}) 
    p('  loaders',list(c))
    for k,v in c.items():
        for q in ((v or {}).get('dehydratedState')or{}).get('queries',[]) if isinstance(v,dict) else []:
            p('  key',k,json.dumps(q.get('queryKey'))[:500])
            sb=((q.get('state')or{}).get('data')or{})
            if isinstance(sb,dict) and sb.get('searchBusinesses'): p('  lkeys',sorted((sb['searchBusinesses']['results'][0].get('listing')or{}).keys()))
out.close()
