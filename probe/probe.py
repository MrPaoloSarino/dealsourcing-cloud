import json,os,re,time
from urllib.parse import urljoin
from curl_cffi import requests as http
S=http.Session(); os.makedirs('probe/out',exist_ok=True); log=[]
def get(name,url):
    try:
        r=S.get(url,timeout=40,impersonate='chrome'); t=r.text or ''
        open(f'probe/out/{name}','w',encoding='utf-8').write(t); log.append([name,url,r.status_code,len(t),r.url,r.headers.get('server','')])
        time.sleep(3); return t if r.status_code==200 else ''
    except Exception as e: log.append([name,url,'ERR '+str(e)[:150]]); return ''
def first(t,rx,base,n=2):
    seen=[]
    for u in re.findall(rx,t):
        u=urljoin(base,u)
        if u not in seen: seen.append(u)
    return seen[:n]
for s,root in dict(vaid='https://v-aidgroup.com',ibex='https://www.ibexbeyond.com',synergy='https://synergybb.com',viking='https://www.vikingmergers.com').items():
    get(f'{s}_robots.txt',root+'/robots.txt'); get(f'{s}_sitemap.xml',root+'/sitemap.xml')
t=get('vaid_1.html','https://v-aidgroup.com/business-for-sale/'); print(re.findall(r'href="([^"]*(?:page|pg)[^"]*)"',t)[:20])
for n,u in enumerate(first(t,r'href="([^"]*(?:/page/2|paged?=2|pg=2)[^"]*)"','https://v-aidgroup.com/',1)): get('vaid_2.html',u)
for n,u in enumerate(first(t,r'href="([^"]*/listing/[^"]+)"','https://v-aidgroup.com/')): get(f'vaid_d{n}.html',u)
t=get('ibex_1.html','https://www.ibexbeyond.com/buy-a-business/')
for n,u in enumerate(first(t,r'href="([^"]*/buybusiness/[^"]+)"','https://www.ibexbeyond.com/',3)): get(f'ibex_d{n}.html',u)
t=get('synergy_1.html','https://synergybb.com/businesses-for-sale/'); get('synergy_2.html','https://synergybb.com/businesses-for-sale/page/2/'); get('synergy_2b.html','https://synergybb.com/businesses-for-sale/?page=2')
for n,u in enumerate(first(t,r'href="([^"]*/(?:businesses-for-sale|listing|listings|business)/[a-z0-9][^"]{12,})"','https://synergybb.com/')): get(f'synergy_d{n}.html',u)
t=get('viking_1.html','https://www.vikingmergers.com/businesses-for-sale/')
for n,u in enumerate(first(t,r'href="([^"]*/(?:businesses-for-sale|listing|listings|business|business-for-sale)/[a-z0-9][^"]{8,})"','https://www.vikingmergers.com/')): get(f'viking_d{n}.html',u)
json.dump(log,open('probe/out/log.json','w'),indent=1); print(json.dumps(log,indent=1))
