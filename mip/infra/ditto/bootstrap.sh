#!/bin/sh
# Creates (or updates) the MQTT connection in Ditto through /api/2/connections, authenticated as "devops".
set -eu
GATEWAY="${DITTO_GATEWAY_URL:-http://ditto-gateway:8080}"
CONNECTION_ID="mip-device-gateway"

umask 077
printf 'user = "devops:%s"\n' "$DITTO_DEVOPS_PASSWORD" > /tmp/curlrc
# "\\n" in the variable becomes the JSON escape "\n" when sed inserts it.
ca=$(awk '{ printf "%s\\\\n", $0 }' /run/secrets/ca_crt)
sed -e "s|__MQTT_PASSWORD__|$MQTT_DITTO_PASSWORD|" -e "s|__CA__|$ca|" /bootstrap/mqtt-connection.template.json > /tmp/connection.json

i=0
until code=$(curl -s -K /tmp/curlrc -o /tmp/response -w '%{http_code}' -X PUT -H 'Content-Type: application/json' \
               --data-binary @/tmp/connection.json "$GATEWAY/api/2/connections/$CONNECTION_ID?timeout=30s") \
      && { [ "$code" = 200 ] || [ "$code" = 201 ] || [ "$code" = 204 ]; }; do
  i=$((i + 1))
  echo "Ditto answered HTTP ${code:-none} (attempt $i)"
  # Ditto quotes the request in some errors: never log the password in it.
  [ -f /tmp/response ] && sed "s|$MQTT_DITTO_PASSWORD|***|g" /tmp/response | head -c 600 && echo
  [ "$i" -ge 40 ] && exit 1
  sleep 3
done
echo "Ditto connection $CONNECTION_ID is configured (HTTP $code)."
