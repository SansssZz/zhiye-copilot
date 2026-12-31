#!/bin/sh
# Dedicated test stack. The caller supplies four random credentials and a BGE mount.
set -eu
cd "$(dirname "$0")/.."
test -s data/bge/model.safetensors || { echo "Run python fetch_models.py --bge-only first"; exit 1; }
project=zhiye-test-$(date +%s)-$$
dc() { docker compose -p "$project" -f compose.yaml -f compose.full.yaml "$@"; }
probe() { dc exec -T -e KB_DEMO_TEST=temporary app python -m deployment.verify_container "$1"; }
dc config --quiet
dc build app
cleanup() {
  code=$?
  if [ "$code" -ne 0 ]; then
    dc ps --all || true
    dc logs --tail 65 app worker || true
  fi
  dc down -v --remove-orphans
}
trap cleanup EXIT
dc up --wait --wait-timeout 240 -d --no-build app worker prometheus grafana
probe fresh
dc stop redis
probe degraded
dc start redis
dc restart app
dc up --wait --wait-timeout 180 -d --no-build app worker prometheus grafana
probe restart
# Test the running exporter and the provisioned dashboard, not just the YAML files.
python3 - <<'PY'
import urllib.request, base64, json, time, os
auth=base64.b64encode(("admin:"+os.environ["GRAFANA_PASSWORD"]).encode()).decode()
def get(port,path):
    headers={"Authorization":"Basic "+auth} if port==3000 else {}
    req=urllib.request.Request("http://127.0.0.1:"+str(port)+path, headers=headers)
    with urllib.request.urlopen(req, timeout=3) as response:
        return json.load(response)
for _ in range(45):
    try:
        up=get(9090,"/api/v1/query?query=up%7Bjob%3D%22zhiye%22%7D")["data"]["result"]
        dashboard=get(3000,"/api/dashboards/uid/zhiye")["dashboard"]
        if up and up[0]["value"][1]=="1" and dashboard["panels"]:
            print("PASS live Prometheus target and Grafana provisioned dashboard")
            break
    except (OSError,ValueError,KeyError):
        pass
    time.sleep(2)
else:
    raise SystemExit("Monitoring check failed")
PY
test "$(dc ps --services --status running | wc -l | tr -d ' ')" = 7
echo "PASS seven services"
