import json,subprocess,re,sys
def gh(*a):
    return subprocess.run(['gh',*a],capture_output=True,text=True).stdout
items="""ThangVuNguyenViet/software-factory 801 827 800 799 873 802 682 736 591 698 284 244 685 679 662
Braise-Lab/carehub 1209 1216 1190 1227 825 831 814 618 757 846 1208 626"""
def files(repo,pr):
    out=gh('api',f'repos/{repo}/pulls/{pr}/files','--paginate','-q','.[].filename')
    return set(out.split())
for line in items.splitlines():
    repo,*nums=line.split()
    for n in nums:
        cs=json.loads(gh('api',f'repos/{repo}/issues/{n}/comments','--paginate') or '[]')
        arts={}
        for c in cs:
            m=re.search(r'```json\n(.*?)\n```',c['body'],re.S)
            if m and 'dispatch:workers' in c['body']:
                try: arts.update(json.loads(m.group(1)).get('artifacts',{}))
                except Exception: pass
        on=arts.get('stack-on'); pr=str(arts.get('pr') or '').rsplit('/',1)[-1]; bpr=arts.get('stack-base-pr')
        if not on: continue
        if not pr or not bpr:
            print(repo,n,'on',on,'pr',pr,'basepr',bpr,'(no pr yet)'); continue
        brepo=on.split('#')[0]
        a=files(repo,pr); b=files(brepo,bpr)
        print(f'{repo}#{n} PR#{pr} on {on} PR#{bpr}: own {len(a)} files, base {len(b)}, overlap {sorted(a&b)[:6]} hot={[k for k in arts if k.startswith(("hot-stack","prose-linked"))]}')
