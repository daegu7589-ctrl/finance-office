import re,sys,os,glob
D=sys.argv[1]
# 판 번호는 숫자로 견준다(_v10이 _v9보다 뒤). 문서별 마지막 판이 기준이 된다
def order(p): return [int(x) if x.isdigit() else x for x in re.split(r'(\d+)',os.path.basename(p))]
files={os.path.basename(p):open(p,encoding='utf-8').read() for p in sorted(glob.glob(D+'/*.md'),key=order)}
S={k[:2]:{m.group(1) for m in re.finditer(r'^#{2,3} (\d+(?:\.\d+)?)[\. ]',v,re.M)} for k,v in files.items()}
def expand(spec):
    out=[]
    for part in spec.split('·'):
        if '~' in part:
            a,b=part.split('~')
            if '.' in a: p,x=a.split('.'); out+=[f'{p}.{i}' for i in range(int(x),int(b.split('.')[-1])+1)]
            else: out+=[str(i) for i in range(int(a),int(b.split('.')[0])+1)]
        else: out.append(part)
    return out
# 문서 묶음 밖의 문서: 날짜로 시작하는 보고서 파일과 「설계안 v5」 같은 이름. 절을 대조할 수 없어 건수만 센다
EXT='외부'
anchor=re.compile(r'(?P<ext>(?<!\d)\d{8}_[^\s`|,;()「」]+|(?:설계안|설계서|검토서|보고서|재점검)(?: v\d+)?)|`(\d{2})`|(?<!\d)(\d{2})_[A-Z_]+|정본|프로젝트 지침|지침')
# 앵커와 절 번호가 바로 이어져 있는가: `05_ADVISOR_ORG.md` 3.7, 정본의 3절
tail=re.compile(r'(?:_v(?:\d+|N\+1|N))?(?:\.md)?[`」』)]*의? ?')
SPEC=r'(\d+(?:\.\d+)?(?:[~·]\d+(?:\.\d+)?)*)'
ref=re.compile(r'(?<![\d.A-Za-z_-])'+SPEC+r'(절|(?=에 있다|에 |의 ))')
# 접미어(절·에·의) 없는 절 번호. 뒤가 문장부호·조사·「참조」일 때만 보고, 단위가 붙은 수(3개, 0.2%)는 뺀다
END=(r'\s*(?:[,;:()\]」』|/]|$)|\.(?!\d)|\s+(?:참조|참고|및)'
     r'|(?:에서|에는|에|의|과|와|을|를|은|는|이|가|도|으로|로|부터|까지|만)(?=[\s,.;:)」|]|$)')
UNIT=r'\s+(?:%|배|개|건|명|원|천|만|억|조|년|월|일|주|시간|분|초|점|안|회)'
bare=re.compile(r'(?<![\d.A-Za-z_$~·-])'+SPEC+rf'(?={END}|(?!{UNIT})\s)')
bare_int=re.compile(SPEC+rf'(?={END})')
# 「정본에서 채우는 절」처럼 절로 끝나는 열에 「2 사명·비전, 15 가설 장부」로 적은 번호
listed=re.compile(r'(?:^|,)\s*'+SPEC+rf'(?!{UNIT})(?=\s+\S)')
def target(a):
    if a.group('ext'): return EXT
    if a.group(2): return a.group(2)
    if a.group(3): return a.group(3)
    return '10' if a.group(0)=='정본' else '00'
def anchors(s):
    # `NN`은 문서 번호일 때만 앵커로 본다. NN_NAME은 없는 문서라도 앵커로 두어 「없음」으로 잡는다
    return [a for a in anchor.finditer(s) if not a.group(2) or a.group(2) in S]
def direct(a,pre): return a is not None and tail.fullmatch(pre,a.end()) is not None
def header_target(cell):
    # 「정본 위치」·「정본 절」처럼 절의 소속 문서를 밝힌 열 머리글
    if not re.search('위치|절',cell): return None
    anc=[a for a in anchors(cell) if target(a)!=EXT]
    return target(anc[-1]) if anc else None
def resolve(fn,pre,header):
    """절 번호 앞 문맥(pre)으로 (대상 문서, 판단 방식, 바로 이어짐)을 정한다."""
    anc=anchors(pre)
    if anc and direct(anc[-1],pre): return target(anc[-1]),'명시',True
    anc=[a for a in anc if target(a)!=EXT]
    if anc and anc[-1].start()>pre.rfind('|'): return target(anc[-1]),'명시',False
    col=pre.count('|')
    if col<len(header) and header[col]: return header[col],'열머리',False
    if anc: return target(anc[-1]),'명시',False
    return fn[:2],'자기',False
def subsections(num): return {s for s in S.get(num,()) if '.' in s}
def guess(s,tgt,how,seen):
    """대상 문서에 없는 절의 다른 소속을 추정한다. 근거가 하나로 모일 때만 돌려준다."""
    if s in seen: return seen[s]  # 같은 줄에서 앞서 다른 문서의 절로 명시한 번호
    if how=='자기' and '.' in s and not subsections(tgt):
        own=[k for k in S if s in S[k]]
        if len(own)==1: return own[0]
bad=0;total=0;guessed=0;outside=0
for fn,txt in files.items():
    header=[];intable=False
    for ln,line in enumerate(txt.splitlines(),1):
        if line.startswith('|'):
            if not intable:
                header=[header_target(c) for c in line.split('|')]
                lists=[c.strip().endswith('절') for c in line.split('|')]
            intable=True
        else: header=[];intable=False
        found={}
        for m in ref.finditer(line):
            spec=m.group(1)
            if m.group(2)!='절' and '.' not in spec: continue
            if re.fullmatch(r'\d{4}',spec): continue
            found[m.start()]=(spec,*resolve(fn,line[:m.start()],header))
        if not line.startswith('#'):
            for m in bare.finditer(line):
                spec=m.group(1)
                if m.start() in found or re.fullmatch(r'\d{4}',spec): continue
                tgt,how,near=resolve(fn,line[:m.start()],header)
                if near: ok='.' in spec or bare_int.match(line,m.start())
                # 문서 표기가 떨어져 있으면 같은 장의 소절이 있는 문서일 때만 절 번호로 본다
                else: ok='.' in spec and any(s.split('.')[0]==spec.split('.')[0] for s in subsections(tgt))
                if ok: found[m.start()]=(spec,tgt,how,near)
            start=0
            for col,cell in enumerate(line.split('|')):
                if col<len(header) and header[col] and lists[col]:
                    for m in listed.finditer(cell): found.setdefault(start+m.start(1),(m.group(1),header[col],'열머리',False))
                start+=len(cell)+1
        seen={}
        for pos in sorted(found):
            spec,tgt,how,near=found[pos]
            if tgt==EXT: outside+=len(expand(spec)); continue
            for s in expand(spec):
                total+=1
                if s in S.get(tgt,()):
                    if near: seen[s]=tgt
                    continue
                g=None if near else guess(s,tgt,how,seen)
                if g: guessed+=1; print(f'{fn}:{ln} [추정→{g}] {s}절 :: {line.strip()[:160]}')
                else: bad+=1; print(f'{fn}:{ln} [{how}→{tgt}] {s}절 없음 :: {line.strip()[:160]}')
print('절 참조',total,'없음',bad,'추정',guessed,'외부',outside)
