#!/bin/sh
# Container entrypoint for the FinAlly image.
#
# Optional: trust extra CA certificates (e.g. a TLS-inspecting proxy's root CA)
# for outbound HTTPS (OpenRouter, Massive). Set FINALLY_EXTRA_CA_CERT to the
# path of a PEM file *inside the container*; the start scripts bind-mount the
# host file and set this for you. The default trust store is kept: the extra
# certificates are appended to a copy of certifi's bundle.
set -eu

if [ -n "${FINALLY_EXTRA_CA_CERT:-}" ]; then
  if [ -r "$FINALLY_EXTRA_CA_CERT" ]; then
    base="$(python -c 'import certifi; print(certifi.where())' 2>/dev/null || true)"
    [ -r "$base" ] || base=/etc/ssl/certs/ca-certificates.crt
    bundle="${TMPDIR:-/tmp}/finally-ca-bundle.pem"
    cat "$base" "$FINALLY_EXTRA_CA_CERT" > "$bundle"
    export SSL_CERT_FILE="$bundle" REQUESTS_CA_BUNDLE="$bundle"
    echo "finally: trusting extra CA certificate(s) from $FINALLY_EXTRA_CA_CERT" >&2
  else
    echo "finally: FINALLY_EXTRA_CA_CERT=$FINALLY_EXTRA_CA_CERT is not readable; ignoring" >&2
  fi
fi

exec "$@"
