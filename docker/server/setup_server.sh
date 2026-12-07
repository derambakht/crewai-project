#!/usr/bin/env bash
# One-command deployment on a fresh Ubuntu server (docker/server/README.md).
#
#   sudo bash docker/server/setup_server.sh example.com
#
# Safe to run again: existing secrets are kept, containers are rebuilt / restarted.
# Needs crewai-core/backend/.env (OPENAI_API_KEY, MCP_HUB_TOKEN) - copied from .env.example if missing.
set -euo pipefail

DOMAIN="${1:-${SITE_DOMAIN:-}}"
[ -n "$DOMAIN" ] || { echo "usage: $0 <domain>"; exit 1; }
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"
CREDS=/root/crewai-credentials.txt

echo "==> 1/6 packages (Docker, firewall)"
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1 || ! command -v ufw >/dev/null; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose-v2 docker-buildx ufw python3 openssl >/dev/null
fi
systemctl enable --now docker >/dev/null

echo "==> 2/6 firewall: only SSH, HTTP, HTTPS"
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443 >/dev/null
ufw --force enable >/dev/null

echo "==> 3/6 secrets"
[ -f .env ] || cp .env.example .env
setenv() {  # setenv FILE KEY VALUE  (replace or append; value written literally)
  local file="$1" key="$2" value="$3"
  if grep -q "^${key}=" "$file"; then
    python3 - "$file" "$key" "$value" <<'PY'
import sys, re
f, k, v = sys.argv[1:]
text = open(f, encoding="utf-8").read()
text = re.sub(rf"^{re.escape(k)}=.*$", lambda m: f"{k}={v}", text, count=1, flags=re.M)
open(f, "w", encoding="utf-8").write(text)
PY
  else
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
}
getenv() { grep -E "^$2=" "$1" | head -1 | cut -d= -f2- || true; }

if [ "$(getenv .env HUB_ADMIN_TOKEN)" = "change-me" ] || [ -z "$(getenv .env HUB_ADMIN_TOKEN)" ]; then
  setenv .env HUB_ADMIN_TOKEN "$(openssl rand -hex 32)"
fi
setenv .env SITE_DOMAIN "$DOMAIN"
[ -n "$(getenv .env SITE_USER)" ] || setenv .env SITE_USER admin
# login of the site (api/auth.py): PBKDF2 hash of the password + secret of the session cookie
[ -n "$(getenv .env APP_AUTH_SECRET)" ] || setenv .env APP_AUTH_SECRET "$(openssl rand -hex 32)"
if [ -z "$(getenv .env APP_AUTH_PASSWORD_HASH)" ]; then
  touch "$CREDS"; chmod 600 "$CREDS"
  # keep the password of an earlier install (it was the basic-auth password before)
  SITE_PASSWORD="$(grep '^chatbot ' "$CREDS" | sed -E 's/.*password: //' || true)"
  [ -n "$SITE_PASSWORD" ] || SITE_PASSWORD="$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20)"
  HASH="$(python3 -c 'import hashlib,secrets,sys;s=secrets.token_bytes(16);i=600000;print(f"pbkdf2_sha256:{i}:{s.hex()}:"+hashlib.pbkdf2_hmac("sha256",sys.argv[1].encode(),s,i).hex())' "$SITE_PASSWORD")"
  setenv .env APP_AUTH_PASSWORD_HASH "$HASH"
  sed -i '/^SITE_PASSWORD_HASH=/d' .env
  python3 - "$CREDS" "chatbot  https://$DOMAIN  user: $(getenv .env SITE_USER)  password: $SITE_PASSWORD" <<'PY'
import sys
f, line = sys.argv[1:]
lines = [l for l in open(f, encoding="utf-8").read().splitlines() if not l.startswith("chatbot ")]
open(f, "w", encoding="utf-8").write("\n".join(lines + [line]) + "\n")
PY
fi
chmod 600 .env

[ -f crewai-core/backend/.env ] || cp crewai-core/backend/.env.example crewai-core/backend/.env
chmod 600 crewai-core/backend/.env
python3 docker/langfuse/setup_local.py --public-url "https://langfuse.$DOMAIN" >/dev/null
chmod 600 docker/langfuse/.env
python3 - "$CREDS" "$(getenv docker/langfuse/.env LANGFUSE_INIT_USER_EMAIL)" \
  "$(getenv docker/langfuse/.env LANGFUSE_INIT_USER_PASSWORD)" "$DOMAIN" <<'PY'
import sys
f, email, pw, domain = sys.argv[1:]
lines = [l for l in open(f, encoding="utf-8").read().splitlines() if not l.startswith("langfuse ")]
lines.append(f"langfuse https://langfuse.{domain}  user: {email}  password: {pw}")
open(f, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY

echo "==> 4/6 Langfuse"
docker compose -f docker/langfuse/docker-compose.yml up -d

echo "==> 5/6 platform + HTTPS (build takes a few minutes the first time)"
docker compose -f docker-compose.yml -f docker/server/docker-compose.server.yml up -d --build

echo "==> 6/6 status"
docker compose -f docker-compose.yml -f docker/server/docker-compose.server.yml ps --format 'table {{.Service}}\t{{.Status}}'
echo
echo "Chatbot : https://$DOMAIN"
echo "Langfuse: https://langfuse.$DOMAIN"
echo "Logins  : $CREDS (root only)"
echo "DNS     : A records $DOMAIN, www.$DOMAIN and langfuse.$DOMAIN -> this server; Caddy gets the certificates"
