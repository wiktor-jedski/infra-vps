#!/bin/sh
set -e

# Preserve the image's cache, streaming, header and SPA rules.
cd /var/cache/nginx
sed -e 's/listen 80;/listen 8080;/' \
    -e 's|http://backend:8080|http://changes-api.changes.svc.cluster.local:8080|' \
    /etc/nginx/conf.d/default.conf > server.conf
grep -Fq 'proxy_pass http://changes-api.changes.svc.cluster.local:8080;' server.conf
exec nginx -c /scripts/nginx.conf -g 'daemon off;'
