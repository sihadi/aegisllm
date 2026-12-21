#!/bin/sh
# Certificat auto-signé créé au premier démarrage (volume « certs »), valable 365 jours.
# Pour un vrai domaine : déposer fullchain/privkey sous ces noms dans le volume.
set -eu
DIR=/etc/nginx/certs
if [ ! -s "$DIR/aegis.crt" ] || [ ! -s "$DIR/aegis.key" ]; then
  echo "certificat auto-signé pour ${TLS_HOSTNAME:-localhost}"
  openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
    -keyout "$DIR/aegis.key" -out "$DIR/aegis.crt" \
    -subj "/CN=${TLS_HOSTNAME:-localhost}/O=AegisLLM" \
    -addext "subjectAltName=DNS:${TLS_HOSTNAME:-localhost},DNS:localhost,IP:127.0.0.1" 2>/dev/null
  chmod 0600 "$DIR/aegis.key"
fi
