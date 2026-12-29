#!/bin/sh
# Generate project-local credentials once. Never echo key material.
set -eu
umask 077
cd "${VT_ROOT:?}"
if test -e db/ready; then
  for name in writer reader broker; do
    test -s "$name/client.key" && test -s "$name/client.pem" || exit 1
  done
  test -s db/owner.password
  test -s api/password
  exit 0
fi
for path in db broker writer reader api; do
  test -d "$path"
  test -z "$(ls -A "$path")" || exit 1
done
for name in owner writer reader api; do
  openssl rand -hex 32 | tr -d '\n' > "db/$name.password"
  test "$(wc -c < "db/$name.password")" -eq 64
done
cp db/writer.password writer/password
cp db/reader.password reader/password
cp db/api.password api/password
ca=$(mktemp -d)
openssl req -x509 -newkey rsa:3072 -nodes -days 90 -subj /CN=VoltTrace-Dev-CA \
  -keyout "$ca/ca.key" -out "$ca/ca.pem" 2>/dev/null
for role in broker writer reader; do
  cp "$ca/ca.pem" "$role/ca.pem"
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$role" \
    -keyout "$role/client.key" -out "$role/request.csr" 2>/dev/null
  if test "$role" = broker; then
    printf '%s\n' 'subjectAltName=DNS:broker,DNS:localhost,IP:127.0.0.1' 'extendedKeyUsage=serverAuth' > extensions
  else
    printf '%s\n' 'extendedKeyUsage=clientAuth' > extensions
  fi
  openssl x509 -req -in "$role/request.csr" -CA "$ca/ca.pem" -CAkey "$ca/ca.key" \
    -CAcreateserial -days 60 -extfile extensions -out "$role/client.pem"
done
mkdir broker/data
touch db/ready
