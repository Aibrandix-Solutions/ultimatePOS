#!/usr/bin/env bash
# Hostinger shared upload over SFTP (SSH key, port 65002). No FTP password.
set -euo pipefail

trim() {
  printf '%s' "$1" | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'
}

HOST="$(trim "${SSH_HOST:-}")"
USER="$(trim "${SSH_USER:-}")"
PORT="$(trim "${SSH_PORT:-}")"
LOCAL="${LOCAL_DIR:-}"
REMOTE="${REMOTE_DIR:-}"
KEY="${SSH_KEY_PATH:-/tmp/pos_ssh_key}"

if [[ -z "$HOST" || -z "$USER" ]]; then
  echo "::error::POS_SSH_HOST and POS_SSH_USER are required."
  exit 1
fi

if [[ -z "$PORT" || "$PORT" == "22" ]]; then
  echo "POS_SSH_PORT is '${PORT:-empty}'; using Hostinger shared port 65002"
  PORT=65002
fi

if [[ "$HOST" == http://* || "$HOST" == https://* || "$HOST" == *hostingersite.com* ]]; then
  echo "::error::POS_SSH_HOST must be the SSH IP from hPanel → Advanced → SSH Access, not the website hostname."
  exit 1
fi

if [[ ! -f "$KEY" ]]; then
  echo "::error::SSH key file missing at $KEY"
  exit 1
fi

if [[ ! -d "$LOCAL" ]]; then
  echo "::error::Local directory missing: $LOCAL"
  exit 1
fi

chmod 600 "$KEY"
mkdir -p ~/.ssh
chmod 700 ~/.ssh

echo "SFTP $USER@$HOST:$PORT -> $REMOTE"
echo "Seeding known_hosts and checking TCP on port $PORT..."

connected=0
for attempt in 1 2 3 4 5; do
  scan_out="$(ssh-keyscan -p "$PORT" -T 30 -H "$HOST" 2>/tmp/keyscan.err || true)"
  if [[ -n "$scan_out" ]]; then
    printf '%s\n' "$scan_out" >> ~/.ssh/known_hosts
    connected=1
    echo "SSH port $PORT is reachable (attempt $attempt)"
    break
  fi
  echo "TCP/ssh-keyscan attempt $attempt/5 failed"
  cat /tmp/keyscan.err || true
  sleep 8
done

if [[ "$connected" -ne 1 ]]; then
  echo "::error::GitHub runner cannot open $HOST:$PORT. Hostinger shared SSH is port 65002 (not 22). POS_SSH_HOST must be the SSH IP from hPanel. If the IP/port are correct, Hostinger is blocking this runner IP — use Actions → Re-run jobs to get a new runner."
  exit 1
fi

# lftp uses the SSH key via OpenSSH. SFTP subsystem works even when the
# account shell is nologin (so rsync/ssh commands would fail).
lftp -c "
set sftp:auto-confirm yes
set sftp:connect-program ssh -a -x -i $KEY -p $PORT -o IdentitiesOnly=yes -o PreferredAuthentications=publickey -o PasswordAuthentication=no -o StrictHostKeyChecking=accept-new -o ConnectTimeout=30 -o ServerAliveInterval=15 -o IPQoS=none
set net:timeout 30
set net:max-retries 5
set net:reconnect-interval-base 8
open sftp://$USER@$HOST
mkdir -p $REMOTE
lcd $LOCAL
cd $REMOTE
mirror -R --parallel=3 --exclude-glob .env --exclude-glob .git --exclude-glob .github
bye
"

echo "SFTP upload OK $LOCAL -> $REMOTE"
