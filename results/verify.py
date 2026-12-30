"""Independent check: recompute all truth facts from the sealed raw data, compare; then prove the scorer catches one changed number per build."""
import csv,json,glob,pathlib,collections,subprocess,sys,tempfile,shutil
H=pathlib.Path('sealed-60').resolve()
def calc(d):
    rd=lambda n:list(csv.DictReader(open(d/n)))
    today=(d/'today.txt').read_text().strip(); P=rd('purchases.csv'); rate={r['month']:float(r['usd_to_dop']) for r in rd('rates.csv')}
    dead={r['refers_to'] for r in P if r['type'] in('correction','deleted')}
    F=collections.defaultdict(float)
    for r in P:
        if r['type']=='deleted' or r['id'] in dead: continue
        m=r['date'][:7]; a=float(r['amount'])*(rate[m] if r['currency']=='USD' else 1); a=-abs(a) if r['type']=='refund' else a
        for k in((m,r['category']),(m,'all'),('all',r['category']),('all','all')): F[('spent',)+k]+=a
    for b in rd('budget.csv'):
        k=(b['month'],b['category']); F[('budget',)+k]=float(b['amount_dop']); F[('over_budget',)+k]=max(0,F.get(('spent',)+k,0)-float(b['amount_dop']))
    W=[r['date'] for r in rd('workouts.csv')]; S=[(r['date'],float(r['hours'])) for r in rd('sleep.csv')]
    for m in {x[:7] for x in W}|{x[:7] for x,_ in S}|{'all'}:
        i=lambda x:m=='all' or x.startswith(m)
        F['workouts',m,'all']=sum(map(i,W)); s=[(x,h) for x,h in S if i(x)]
        if s: F['hours_slept',m,'all']=sum(h for _,h in s)/len(s)
        for n,t in(('bad',[x for x,h in s if h<6]),('other',[x for x,h in s if h>=6])):
            if t: F[f'trained_after_{n}_night',m,'all']=100*sum(x in W for x in t)/len(t)
    return F
for s in 'ab':
    F=calc(H/f'data-{s}'); T=json.load(open(H/f'truth-{s}.json'))['facts']
    bad=[(t,F.get(tuple(t[:3]))) for t in T if abs(F.get(tuple(t[:3]),1e9)-t[3])>.02]; print(s,'truth facts',len(T),'differ from my own sum:',len(bad),bad[:5])
caught=0;n=0
for f in sorted(glob.glob('results/*/b')):
    q=f.split('/')[1].split('-')[1]; req=json.load(open(H/'truth-b.json'))['required'][q][0]
    with tempfile.TemporaryDirectory() as t:
        shutil.copy(f+'/index.html',t); J=json.load(open(f+'/facts.json'))
        for x in J:
            if [x['measure'],x['period'],x['group'].lower()]==req: x['value']+=7
        json.dump(J,open(t+'/facts.json','w')); n+=1
        caught+=subprocess.run([sys.executable,'-I','score/score.py','--truth',H/'truth-b.json','--request',q,'--out',t],capture_output=True).returncode==1
print('changed number caught',caught,'of',n)
