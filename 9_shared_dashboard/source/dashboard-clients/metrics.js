(function(global){
  const sum=a=>(a||[]).reduce((s,n)=>s+n,0);
  function eligible(p,min=100){return !!p&&p.op>=min&&p.r!=null;}
  function wilson(k,n){if(!n)return 0;const z=1.96,p=k/n,z2=z*z;return (p+z2/(2*n)-z*Math.sqrt((p*(1-p)+z2/(4*n))/n))/(1+z2/n);}
  function period(p,months){let k=0,n=0;if(!p.m0||!months)return[k,n];let[y,m]=p.m0.split('-').map(Number);for(let i=0;i<(p.cp||[]).length;i++){if(months.includes(y+'-'+String(m).padStart(2,'0'))){k+=p.cp[i];n+=p.cp[i]+p.pr[i]}if(++m>12){m=1;y++}}return[k,n];}
  function categories(D){const g={};for(const [pid,p]of Object.entries(D.p)){const o=g[p.c]||(g[p.c]={n:0,pos:0,neg:0,rk:0,rn:0,ek:0,en:0,up:0,top:null});o.n++;o.up+=eligible(p,D.minOp)&&p.up?1:0;o.pos+=sum(p.pr);o.neg+=sum(p.cp);const r=period(p,p.rm),e=period(p,p.bm);o.rk+=r[0];o.rn+=r[1];o.ek+=e[0];o.en+=e[1];const c=p.top?.[0];if(c&&(!o.top||(c[2]||0)>o.top[2]))o.top=[c[0],pid,c[2]||0];}return g;}
  global.BIBI_METRICS={eligible,wilson,categories,sum};
})(globalThis);
