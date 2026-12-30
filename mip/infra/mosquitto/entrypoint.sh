#!/bin/sh
# Mosquitto drops root and wants its credential files private to its own user: copy them from the read-only secrets.
set -eu
mkdir -p /tmp/mip
cp /run/secrets/mosquitto_passwd /tmp/mip/passwd
cp /run/secrets/mosquitto_acl    /tmp/mip/acl
cp /run/secrets/mosquitto_crt    /tmp/mip/server.crt
cp /run/secrets/mosquitto_key    /tmp/mip/server.key
chown -R mosquitto:mosquitto /tmp/mip /mosquitto/data
chmod 700 /tmp/mip && chmod 600 /tmp/mip/*
exec mosquitto -c /mosquitto/config/mosquitto.conf
