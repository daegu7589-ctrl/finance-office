import re,sys,os,glob
D=sys.argv[1]
files={os.path.basename(p):open(p,encoding='utf-8').read() for p in sorted(glob.glob(D+'/*.md'))}
bynum={k[:2]:k for k in files}
S={k[:2]:{m.group(1) for m in re.finditer(r'^#{2,3} (\d+(?:\.\d+)?)[\. ]',v,re.M)} for k,v in files.items()}
def expand(spec):
    out=[]
    for part in spec.split('·'):
        if '~' in part:
            a,b=part.split('~')
            if '.' in a: p,x=a.split('.'); out+=[f'{p}.{i}' for i in range(int(x),int(b.split('.')[-1])+1)]
            else: out+=[str(i) for i in range(int(a),int(b)+1)]
        else: out.append(part)
    return out
anchor=re.compile(r'(?:`(\d{2})`|(\d{2})_[A-Z_]+)|정본|프로젝트 지침|지침')
ref=re.compile(r'(?<![\d.A-Za-z_-])(\d+(?:\.\d+)?(?:[~·]\d+(?:\.\d+)?)*)(절|(?=에 있다|에 |의 ))')
bad=0;total=0;amb=[]
for fn,txt in files.items():
    incode=False
    for ln,line in enumerate(txt.splitlines(),1):
        if line.startswith('```'): incode=not incode
        for m in ref.finditer(line):
            spec=m.group(1)
            if m.group(2)!='절' and '.' not in spec: continue
            if re.fullmatch(r'\d{4}',spec): continue
            pre=line[:m.start()]
            anc=list(anchor.finditer(pre))
            if anc:
                a=anc[-1]; tgt=a.group(1) or a.group(2) or ('10' if a.group(0)=='정본' else '00'); how='명시'
            else: tgt=fn[:2]; how='자기'
            for s in expand(spec):
                total+=1
                if s not in S[tgt]:
                    bad+=1; print(f'{fn}:{ln} [{how}→{tgt}] {s}절 없음 :: {line.strip()[:160]}')
print('절 참조',total,'없음',bad)
