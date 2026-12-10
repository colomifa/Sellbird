#!/bin/sh
set -eu
mkdir -p /data/data /data/.claude
chown sellbird:sellbird /data
chown -R sellbird:sellbird /data/data /data/.claude
export HOME=/home/sellbird
exec setpriv --reuid=10001 --regid=10001 --init-groups python /opt/hosted_entrypoint.py
