"""Blood's awk must loop over arrays in the order GNU awk does, or refuse. Random data and scripts."""
import subprocess,random,os,collections,sys
from concurrent.futures import ThreadPoolExecutor
G=r'C:\Program Files\Git\usr\bin\gawk.exe';B=os.path.abspath(os.path.join(os.path.dirname(__file__),'..','tools','awk.exe'))
E=dict(os.environ,LC_ALL='C');EB=dict(E,BLOODSH_AWK_ORDER='1')
def run(x,p,i,e):
    r=subprocess.run([x]+p,input=i,capture_output=True,env=e,timeout=20);return r.returncode,r.stdout,r.stderr
P=['{a[$1]++} END{for(k in a) print k,a[k]}','{a[$1]+=$2} END{for(k in a) printf "%s=%d\\n",k,a[k]}','{a[$2]=$1} END{for(k in a) print k,a[k]; n=0; for(k in a) if(n++<3) print "top",k}',
'{a[$1,$2]++} END{for(k in a){split(k,p,SUBSEP); print p[1],p[2],a[k]}}','{a[$1]++} END{for(k in a) if(a[k]>m){m=a[k];w=k} print w,m}','{for(i=1;i<=NF;i++) a[$i]++} END{for(k in a) print a[k],k}','{a[$1]++; if(NR%7==0) delete a[$1]} END{for(k in a) print k}',
'{a[$1]=1; b[$2]=1} END{for(k in a) for(j in b) if(k<j) print k,j}','{n=split($0,q," "); for(k in q) print k,q[k]}','{a[$2+0]++} END{for(k in a) print k}','{a[$1]++} NR==20{for(k in a) print "mid",k} END{for(k in a) print k}','{a[$1]++} END{for(k in a){a["new" k]=1; c++} print c}','{a[$1]++} END{for(k in a){delete a[k]; print k}}','NR==1{delete a}{a[$1]++} END{for(k in a) print k}','BEGIN{a["x"];a["y"]} $1 in a{print} {if(!($2 in b)) b[$2]} END{for(k in b) print k}']
def one(s):
    r=random.Random(s);kind=r.randrange(5);n=r.choice([1,3,10,40,200,1500,6000]);sp=r.choice([5,40,300,5000])
    def w():
        v=r.randrange(sp);return [f'u{v}',str(v),f'/api/{v}/x',r.choice(['ERROR','INFO',f'svc-{v}',str(v)]),f'{v%200-20}'][kind]
    d=''.join(f'{w()} {r.choice([str(r.randrange(sp)),"k%d"%r.randrange(sp)])}\n' for _ in range(n)).encode();p=r.choice(P)
    a=run(G,[p],d,E);b=run(B,[p],d,EB)
    if b[2] or b[0]==2: return 'refused',p,s
    return ('same' if a[:2]==b[:2] else 'WRONG'),p,s
N=int(sys.argv[1]) if len(sys.argv)>1 else 600
with ThreadPoolExecutor(8) as ex: R=list(ex.map(one,range(N)))
print(collections.Counter(x[0] for x in R))
for k in ('WRONG','refused'): print(k,collections.Counter(x[1][:70] for x in R if x[0]==k).most_common(9))
print([x[2] for x in R if x[0]=='WRONG'][:10])
W=[x for x in R if x[0]=='WRONG'];print(f'awk: {len(R)-len(W)}/{len(R)} fine');sys.exit(bool(W) or len([x for x in R if x[0]=='same'])<N//3)
