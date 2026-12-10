#!/bin/sh
set -eu
mkdir -p /data/data /data/.claude
chown sellbird:sellbird /data
chown -R sellbird:sellbird /data/data /data/.claude
exec su -s /bin/sh -c 'exec python /opt/hosted_entrypoint.py' sellbird
