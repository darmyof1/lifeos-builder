import json,glob,statistics as st,pathlib
key=json.load(open('results/review-key.json')); rat=json.load(open('results/ratings.json'))
order=json.load(open('runner/order.json'))['builds']; rec=[]
for b in order:
    r=json.load(open(f"results/{b['nr']:02d}-{b['request']}-{b['version']}/record.json")); r.update(nr=b['nr'],round=b['round']); rec.append(r)
for r in rec: print(r['nr'],r['round'],r['request'],r['version'],'RIGHT' if r['right'] else 'WRONG','a',r['scores']['a']['right'],'b',r['scores']['b']['right'],r['minutes'],r['cost_estimate_usd'],'den',r['permission_denials'],r['checklist_answered'] if r['version']=='checklist' else r['advisers_asked'] if r['version']=='team' else '')
for r in rec:
    for s in 'ab':
        if not r['scores'][s]['right']: p=r['scores'][s]['problems']; print('--',r['nr'],r['request'],r['version'],s,len(p),p[:8])
for v in('alone','checklist','team'):
    x=[r for r in rec if r['version']==v]; m=[r['minutes'] for r in x]
    t={k:sum(r['tokens'][k] for r in x) for k in x[0]['tokens']}
    print(v,'right',sum(r['right'] for r in x),'r1',sum(r['right'] for r in x if r['round']==1),'q',sum(r['questions'] for r in x),'median',st.median(m),'max',max(m),'tot',sum(m),t,sum(t.values()),'cost',round(sum(r['cost_estimate_usd'] for r in x),2))
for k,i in key.items():
    q,l=k.split('-'); print(k,i['version'],i['nr'],rat[q][l],'BEST' if rat[q]['best']==l else '')
print(rec[0]['started'],rec[-1]['started'])
