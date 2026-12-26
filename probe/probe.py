import json,os,re,time
from curl_cffi import requests as http
S=http.Session(); log=[]
def get(name,url,**k):
    r=(S.post if k else S.get)(url,timeout=60,impersonate='chrome',**k); open(f'probe/out/{name}','w',encoding='utf-8').write(r.text or ''); log.append([name,url,r.status_code,len(r.text or '')]); time.sleep(3); return r.text or ''
get('vaid_sm.xml','https://v-aidgroup.com/listing-sitemap.xml'); get('ibex_sm.xml','https://www.ibexbeyond.com/buybusiness-sitemap.xml'); get('ibex_pages.xml','https://www.ibexbeyond.com/page-sitemap.xml')
get('synergy_sm.xml','https://synergybb.com/listing-sitemap.xml'); get('viking_sm.xml','https://www.vikingmergers.com/businesses-sitemap.xml')
get('vaid_p2.html','https://v-aidgroup.com/business-for-sale/?wpv_view_count=596016&wpv_paged=2'); get('vaid_p2b.html','https://v-aidgroup.com/business-for-sale/?wpv_paged=7')
get('synergy_1.html','https://synergybb.com/businesses-for-sale/')
def fw(p,tpl): return dict(action='facetwp_refresh',data=dict(facets={},frozen_facets={},http_params=dict(get=[],uri='businesses-for-sale',url_vars=[]),template=tpl,extras=dict(),soft_refresh=0,is_bfcache=0,first_load=0,paged=p))
for p in (2,19): get(f'synergy_fw{p}.json','https://synergybb.com/wp-json/facetwp/v1/refresh',json=fw(p,'wp'))
t=get('synergy_det.html','https://synergybb.com/listings/epc-services-company-community-solar-energy-storage/')
json.dump(log,open('probe/out/log.json','w'),indent=1)
