import json,os,re,time
from curl_cffi import requests as http
S=http.Session(); log=[]
def get(name,url,**k):
    r=(S.post if k else S.get)(url,timeout=60,impersonate='chrome',**k); open(f'probe/out/{name}','w',encoding='utf-8').write(r.text or ''); log.append([name,url,r.status_code,len(r.text or ''),r.url]); time.sleep(10 if 'ibex' in url else 3); return r.text or ''
get('ibn_robots.txt','https://ibexbeyond.com/robots.txt'); get('ibn_sm.xml','https://ibexbeyond.com/sitemap_index.xml'); get('ibn_home.html','https://ibexbeyond.com/')
get('ibn_list.html','https://ibexbeyond.com/buy-a-business/'); get('ibn_arch.html','https://ibexbeyond.com/buybusines/')
get('ibn_d.html','https://ibexbeyond.com/buybusines/74002ds-electrical-contracting-firm-texas/'); get('ibn_dw.html','https://www.ibexbeyond.com/buybusines/73875ds-sand-gravel-timber-texas/')
get('ibn_sm2.xml','https://ibexbeyond.com/buybusines-sitemap.xml')
def fw(p): return dict(action='facetwp_refresh',data=dict(facets={},frozen_facets={},http_params=dict(get=[],uri='businesses-for-sale',url_vars=[]),template='wp',extras=dict(sort='default'),soft_refresh=1,is_bfcache=1,first_load=0,paged=p))
get('synergy_1.html','https://synergybb.com/businesses-for-sale/')
for p in (2,19): get(f'synergy_fw{p}.json','https://synergybb.com/businesses-for-sale/',json=fw(p))
json.dump(log,open('probe/out/log.json','w'),indent=1)
