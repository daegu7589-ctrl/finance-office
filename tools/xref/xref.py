import re,sys,os,glob,collections
D=sys.argv[1]
# 판 번호는 숫자로 견준다(_v10이 _v9보다 뒤). 문서별 마지막 판이 기준이 된다
def order(p): return [int(x) if x.isdigit() else x for x in re.split(r'(\d+)',os.path.basename(p))]
files={os.path.basename(p):open(p,encoding='utf-8').read() for p in sorted(glob.glob(D+'/*.md'),key=order)}
bynum={k[:2]:k for k in files}
def secs(txt):
    s=set()
    for m in re.finditer(r'^#{2,3} (\d+(?:\.\d+)?)[\. ]',txt,re.M): s.add(m.group(1))
    return s
S={k[:2]:secs(v) for k,v in files.items()}
def expand(spec):
    out=[]
    for part in spec.split('·'):
        if '~' in part:
            a,b=part.split('~')
            if '.' in a:
                p,x=a.split('.'); y=b.split('.')[-1]
                out+= [f'{p}.{i}' for i in range(int(x),int(y)+1)]
            else: out+=[str(i) for i in range(int(a),int(b)+1)]
        else: out.append(part)
    return out
defs=collections.defaultdict(set)
for pat,src,name in [(r'^\| (Q\d-\d+) \|','04','Q'),(r'^\| (G\d-\d+) \|','02','G'),(r'^\| (L-\d+) \|','08','L'),(r'^\| (D-\d+) \|','11','D')]:
    for m in re.finditer(pat,files[bynum[src]],re.M): defs[name].add(m.group(1))
issues=[];n=collections.Counter()
for fn,txt in files.items():
    for ln,line in enumerate(txt.splitlines(),1):
        # file refs with optional section
        # 앞이 숫자면 날짜로 시작하는 보고서 파일명(20261127_G0_...)의 끝 두 자리이므로 뺀다
        for m in re.finditer(r'(?<!\d)(\d{2})_([A-Z_]*[A-Z])(?:_v(\d+|N\+1|N))?(?:\.md)?`?(?: ((?:\d+(?:\.\d+)?)(?:[~·]\d+(?:\.\d+)?)*)절)?',line):
            num,name,ver,sec=m.groups(); n['file']+=1
            if num not in bynum: issues.append((fn,ln,'파일 없음',m.group(0)));continue
            real=bynum[num]
            if not real.startswith(f'{num}_{name}'): issues.append((fn,ln,'파일명 불일치',m.group(0)+' → '+real))
            if sec:
                for s in expand(sec):
                    n['sec']+=1
                    if s not in S[num]: issues.append((fn,ln,'절 없음',f'{m.group(0)} (없는 절 {s}; 있는 절 {sorted(S[num],key=lambda x:[int(i) for i in x.split(".")])})'))
        for m in re.finditer(r'(정본|프로젝트 지침|지침) (\d+(?:[~·]\d+)*)절',line):
            tgt='10' if m.group(1)=='정본' else '00'
            for s in expand(m.group(2)):
                n['sec']+=1
                if s not in S[tgt]: issues.append((fn,ln,'절 없음',m.group(0)))
        # range refs like L-13~L-15, Q0-1~Q0-4, G0-1 ...
        for name,pat in [('Q',r'Q\d-\d+'),('G',r'G\d-\d+'),('L',r'L-\d+'),('D',r'D-\d+')]:
            for m in re.finditer(pat,line):
                n[name]+=1
                if m.group(0) not in defs[name]: issues.append((fn,ln,f'{name} 번호 없음',m.group(0)))
        for m in re.finditer(r'\b(G[0-9])\b',line):
            n['gate']+=1
            if int(m.group(1)[1])>5: issues.append((fn,ln,'게이트 없음',m.group(0)))
for k in sorted(defs): print(k,'정의',len(defs[k]),sorted(defs[k])[:3],'...')
print('검사 건수',dict(n))
print('문제',len(issues))
for i in issues: print(' | '.join(map(str,i)))
