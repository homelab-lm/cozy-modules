"""Finish prerequisites on the new cluster only; never activate module recipes."""
import argparse, base64, datetime, json, os, pathlib, subprocess, time
root=pathlib.Path(__file__).resolve().parents[2]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--secrets-dir',type=pathlib.Path,default=os.environ.get('COZY_CLEANROOM_SECRETS_DIR'),required=not bool(os.environ.get('COZY_CLEANROOM_SECRETS_DIR')))
args=parser.parse_args(); private=pathlib.Path(args.secrets_dir).expanduser().resolve(); pki=private/'pki'; config=private/'talos/kubeconfig'
k=['kubectl','--kubeconfig',str(config)]
def call(args,body=None,quiet=False):
 result=subprocess.run(k+args,input=json.dumps(body) if body is not None else None,text=True,capture_output=True,timeout=30)
 if result.returncode and not quiet: print('Base command pending:',args[0],args[1:4],result.stderr[-600:],flush=True)
 return result
assert call(['config','view','--minify','-o','jsonpath={.clusters[0].cluster.server}']).stdout.strip()=='https://10.0.91.150:6443'
expected={'clean-cp01','clean-cp02','clean-cp03'}
assert {x['metadata']['name'] for x in json.loads(call(['get','nodes','-o','json']).stdout)['items']}==expected
probe=['create','secret','generic','cleanroom-lineage-probe','--from-literal=probe=ready','-n','cozy-system','--dry-run=server','-o','name']
deadline=time.monotonic()+600
while time.monotonic()<deadline and call(probe,quiet=True).returncode: time.sleep(8)
if call(probe,quiet=True).returncode: raise RuntimeError('Lineage Secret admission webhook did not become reachable')
pools=set(); sc=False; tls=False; start=time.monotonic(); last=0; requested={}
while time.monotonic()-start<1200:
 res=call(['get','hr','-A','-o','json'],quiet=True)
 if res.returncode: time.sleep(10); continue
 items=json.loads(res.stdout)['items']; ready={(i['metadata']['namespace'],i['metadata']['name']) for i in items if any(c.get('type')=='Ready' and c.get('status')=='True' for c in i.get('status',{}).get('conditions',[]))}; now=time.monotonic()
 if now-last>=20:
  print(f'Base {len(ready)}/{len(items)} HelmReleases Ready, storage pools {len(pools)}/3, tenant TLS {tls}',flush=True); last=now
  for item in items:
   meta=item['metadata']; key=(meta['namespace'],meta['name']); cond=next((c for c in item.get('status',{}).get('conditions',[]) if c.get('type')=='Ready'),{}); deps=item['spec'].get('dependsOn',[])
   if cond.get('status')=='False' and 'dependency' in cond.get('message','') and deps and now-requested.get(key,0)>60 and all((d.get('namespace',key[0]),d['name']) in ready for d in deps):
    stamp=datetime.datetime.now(datetime.timezone.utc).isoformat(); call(['-n',key[0],'annotate','helmrelease',key[1],f'reconcile.fluxcd.io/requestedAt={stamp}','--overwrite'],quiet=True); requested[key]=now
 if not tls and call(['get','ns','tenant-root','--ignore-not-found','-o','name'],quiet=True).stdout.strip():
  values={'tls.crt':(pki/'wildcard-v2.crt').read_bytes(),'tls.key':(pki/'wildcard.key').read_bytes(),'ca.crt':(pki/'ca-v2.crt').read_bytes()}; doc={'apiVersion':'v1','kind':'Secret','metadata':{'name':'cozystack-wildcard-tls','namespace':'tenant-root'},'type':'kubernetes.io/tls','data':{name:base64.b64encode(value).decode() for name,value in values.items()}}
  result=call(['apply','-f','-'],doc,quiet=True); tls=result.returncode==0
 if len(pools)<3:
  l=['-n','cozy-linstor','exec','deploy/linstor-controller','--','linstor']; result=call(l+['physical-storage','list'],quiet=True)
  if result.returncode==0:
   # Only the fresh, verified SCSI data devices are eligible.
   lines=result.stdout.splitlines(); print('Physical storage inventory confirmed:',result.stdout[-1800:],flush=True) if len(pools)==0 else None
   for node in sorted(expected-pools):
    # Match fresh node and /dev/sdb in the device table, including grouped format.
    listing=call(l+['storage-pool','list'],quiet=True)
    if listing.returncode==0 and any(node in row and '│ data ' in row for row in listing.stdout.splitlines()): pools.add(node); continue
    if f'{node}[/dev/sdb]' not in result.stdout: continue
    result_create=call(l+['ps','cdp','zfs',node,'/dev/sdb','--pool-name','data','--storage-pool','data'])
    if result_create.returncode==0: pools.add(node); print('Cleanroom storage pool created:',node,flush=True)
 if len(pools)==3 and not sc:
  sc=call(['apply','-f',str(root/'scripts/cleanroom/storageclasses.yaml')]).returncode==0
 if tls and sc and len(ready)==len(items) and len(items)>80:
  print('Foundation ready',flush=True); break
 time.sleep(10)
else: print('Foundation preparation limit reached',flush=True); raise SystemExit(1)
