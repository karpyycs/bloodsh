"""Blood's awk must loop over arrays in the order GNU awk does, or refuse. Random data and scripts."""
import tempfile,shutil,subprocess,random,os,collections,sys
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
# Bigger scripts, put together the way models write them.
def script(r):
    f=r.choice(['$1','$2','$3','$4','$5','$6','$NF','$(NF-1)','$0','$9']);k=r.choice(['service','user','ms','rid']);n=r.choice(['4','5','6','7']);v=lambda:r.choice(['c','m','x','n','s','t'])
    val=lambda:r.choice(['$3','$1','NF','NR','FNR','x','m','a[2]','a[2]+0','v["ms"]','v["ms"]+0','substr($6,4)','substr($6,4)+0','length($0)','"q"','""','0','500','index($0,"=")','toupper($3)','n/3','x*1.5','int(n/7)','n%5','-x','!x','a[1] a[2]','x "" n','$NF','$9','$(NF+1)','FILENAME'])
    cond=lambda:r.choice(['$3=="ERROR"','$3!="INFO"','/ERROR/','!/INFO/','$4 ~ /=a/','$i ~ /^ms=/','NR%50==0','x>m','a[2]>500','a[2]+0>500',val()+r.choice(['==','<','>','>=','!='])+val(),'!(x in c1)','(x,n) in c2','x','x&&n','x||!n','a[1]=="ms"','length(x)>3','x ~ "^[0-9]+$"','match($0,/ms=[0-9]+/)'])
    def st(d):
        o=[lambda:f'split({f},a,"=")',lambda:f'split($0,a,/[ =]/)',lambda:f'{v()}={val()}',lambda:f'{v()}+={val()}',lambda:f'c1[{val()}]++',lambda:f'c1[{val()}]+={val()}',lambda:f'c2[{val()},{val()}]={val()}',lambda:f'x={f}; sub(/^[a-z]+=/,"",x)',lambda:f'n=gsub(/[0-9]/,"#",x)',lambda:f't=t substr({val()},1,2)',lambda:'v[a[1]]=a[2]',lambda:'if(match($0,/ms=[0-9]+/)) x=substr($0,RSTART+3,RLENGTH-3)',lambda:'$2="z"',lambda:'delete v',lambda:f'{v()}++',lambda:'x=sprintf("%05.1f|%-6s|%d",n,$3,x)',lambda:'x=$4 ":" $5']
        if d: o+=[lambda:f'if({cond()}) {st(0)}; else {st(0)}',lambda:f'if({cond()}){{{st(0)}; {st(0)}}}',lambda:f'for(i=1;i<=NF;i++){{{st(0)}; {st(0)}}}',lambda:f'for(i=NF;i>0;i--) if($i ~ /^{k}=/) x=substr($i,index($i,"=")+1)',lambda:f'if(NR%{r.choice([97,301])}==0) print {val()}, {val()}',lambda:'i=0; while(i<3){i++; if(i==2) continue; n+=i}',lambda:'if(NR>900) next']
        return r.choice(o)()
    B=''.join(f'{r.choice(["","",cond()])}{{{"; ".join(st(1) for _ in range(r.randrange(1,5)))}}}\n' for _ in range(r.randrange(1,4)))
    E='; '.join(r.sample(['for(k in c1) print k, c1[k]','for(k in c1) if(c1[k]>m){m=c1[k]; x=k}','print x, m, n, s, t','printf "%s %d %.3f %5s|%-5s|\\n", x, m, n, s, substr(t,1,20)','for(k in c2){split(k,p,SUBSEP); print p[1], p[2], c2[k]}','for(k in v) print k "=" v[k]','print length(c1), length(v)','print NR, NF, $0','for(k in c1) z++; print z+0','printf("n=%s\\n", n)','print n/7, m*1.1, x+0','print "ERRORS " n','print (x>m), (n==0), (x>=1 ? "y" : "z")'],r.randrange(1,5)))
    P=r.choice(['','','','BEGIN{OFS="|"}\n','BEGIN{ORS=";\\n"; m=-1}\n','BEGIN{FS="="}\n','BEGIN{SUBSEP=":"}\n'])
    return P+B+'END{'+E+'}'
T=tempfile.mkdtemp(prefix='bloodsh-awk-')
def big(s):
    r=random.Random(s);lines=[f'2026-12-{r.randrange(1,28):02d} 00:00:{i%60:02d} {r.choice(["INFO","WARN","ERROR"])} service={r.choice(["api","auth","web","db"])} user=u{r.randrange(r.choice([5,400]))} ms={r.choice([r.randrange(1200),0,"","1e3","007"])} rid={r.randrange(16**8):08x}' for i in range(r.choice([3,60,1000]))]
    if r.random()<.2: lines[r.randrange(len(lines))]=r.choice(['','  x  ','a=b=c','7'])
    p=script(r);d='\n'.join(lines).encode()+r.choice([b'\n',b'\n',b''])
    f=[]
    if 'FILENAME' in p or s%4==0:
        f=[os.path.join(T,f'{s}.log')];open(f[0],'wb').write(d)
    a=run(G,[p]+f,d,E);b=run(B,[p]+f,d,EB)
    # GNU awk gives up after length() of an array nothing was put in.
    if b'attempt to use scalar' in a[2]: return 'refused',p,s
    if b[2] or b[0]==2: return ('refused' if b[0]==2 or a[2] or b'order' in b[2] else 'WRONG'),p,s
    return ('same' if a[:2]==b[:2] and not a[2] else 'warned' if a[:2]==b[:2] else 'WRONG'),p,s
N=int(sys.argv[1]) if len(sys.argv)>1 else 600
with ThreadPoolExecutor(8) as ex: R=list(ex.map(one,range(N)))+list(ex.map(big,range(int(os.environ.get('SEED','0'))*100000,int(os.environ.get('SEED','0'))*100000+N)))
shutil.rmtree(T,ignore_errors=True)
print(collections.Counter(x[0] for x in R))
for k in ('WRONG','refused'): print(k,collections.Counter(x[1][:70] for x in R if x[0]==k).most_common(9))
print([x[2] for x in R if x[0]=='WRONG'][:10])
W=[x for x in R if x[0]=='WRONG'];print(f'awk: {len(R)-len(W)}/{len(R)} fine');sys.exit(bool(W) or len([x for x in R if x[0]=='same'])<N//2)
