#!/bin/sh
set -eu
base=http://127.0.0.1:8768
for n in $(seq 1 90); do
 if curl -fsS "$base/health" 2>/dev/null; then break; fi
 sleep 2
done
python3 - <<'PY'
import json,os,urllib.request,time
def call(path,body=None):
    request=urllib.request.Request("http://127.0.0.1:8768"+path,headers={"Authorization":"Bearer "+os.environ['MEMBER_TOKEN'],"Content-Type":"application/json"},data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(request,timeout=90) as r:
        assert r.headers.get("X-Request-ID")
        return json.load(r)
docs=call('/documents')
assert docs
answer=call('/ask',{"q":"仓库访问","mode":"extract"})
assert any('仓库' in x['name'] for x in answer['docs'])
job=call('/jobs/snapshot',{})['id']
for i in range(30):
    result=call('/jobs/'+job)
    if result['state']=='SUCCESS':break
    time.sleep(1)
assert result['state']=='SUCCESS'
print('Documents, retrieval, worker: OK')
for i in range(20):
    with urllib.request.urlopen('http://127.0.0.1:9090/api/v1/query?query=up') as r:
        if any(x['metric']['job']=='zhiye' and x['value'][1]=='1' for x in json.load(r)['data']['result']):break
    time.sleep(2)
else:raise RuntimeError("scrape failed")
print('Prometheus scrape: OK')
PY
curl -fsS http://127.0.0.1:3000/api/health
