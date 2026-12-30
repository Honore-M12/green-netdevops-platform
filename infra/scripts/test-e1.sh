#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
require curl kubectl python3
for url in http://127.0.0.1:8081/ http://127.0.0.1:8082/health http://127.0.0.1:9090/-/ready http://127.0.0.1:3000/api/health; do
  curl --fail --silent --show-error --max-time 10 "$url" -o /dev/null
  echo "OK $url"
done
k -n apps run e1-host --rm -i --restart=Never --image=python:3.12-slim -- \
  python -c "import socket,urllib.request; print(socket.gethostbyname('host.k3d.internal')); print(urllib.request.urlopen('http://host.k3d.internal:8082/health', timeout=10).read().decode())"
