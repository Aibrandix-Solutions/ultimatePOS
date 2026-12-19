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

echo "SFTP ${USER}@${HOST}:${PORT} -> ${REMOTE}"
echo "Seeding known_hosts and checking TCP on port ${PORT}..."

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
  echo "::error::GitHub runner cannot open ${HOST}:${PORT}. Hostinger shared SSH is port 65002. POS_SSH_HOST must be the SSH IP from hPanel."
  exit 1
fi

# Load the deploy key so ssh/lftp never fall back to user "runner".
eval "$(ssh-agent -s)"
ssh-add -D >/dev/null 2>&1 || true
ssh-add "$KEY"

cat > ~/.ssh/config <<EOF
Host hostinger
  HostName ${HOST}
  User ${USER}
  Port ${PORT}
  IdentityFile ${KEY}
  IdentitiesOnly yes
  PreferredAuthentications publickey
  PasswordAuthentication no
  PubkeyAuthentication yes
  StrictHostKeyChecking accept-new
  UserKnownHostsFile ${HOME}/.ssh/known_hosts
  ConnectTimeout 30
  ServerAliveInterval 15
  IPQoS none
EOF
chmod 600 ~/.ssh/config

echo "Testing SFTP as ${USER} (not runner)..."
if ! printf 'bye\n' | sftp -F "$HOME/.ssh/config" -b - hostinger >/tmp/sftp_auth.out 2>/tmp/sftp_auth.err; then
  echo "::error::SFTP publickey login failed for ${USER}. Add this public key in hPanel → Advanced → SSH Access → SSH keys:"
  ssh-keygen -y -f "$KEY" || true
  echo "--- stderr ---"
  cat /tmp/sftp_auth.err || true
  exit 1
fi
echo "SFTP login OK as ${USER}"

echo "Remote home layout:"
printf 'pwd\nls\nbye\n' | sftp -F "$HOME/.ssh/config" -b - hostinger 2>&1 || true

sftp_exists() {
  printf 'cd %s\nbye\n' "$1" | sftp -q -F "$HOME/.ssh/config" -b - hostinger >/dev/null 2>&1
}

# Hostinger SFTP "mkdir Failure" usually means the directory already exists,
# or the session is chrooted (home / public_html) so the long domains/... path is wrong.
candidates=("$REMOTE")
case "$REMOTE" in
  */public_html/laravel)
    candidates+=("public_html/laravel" "laravel")
    ;;
  */public_html)
    candidates+=("public_html" ".")
    ;;
esac

RESOLVED=""
for cand in "${candidates[@]}"; do
  echo "Trying remote path: ${cand}"
  if sftp_exists "$cand"; then
    RESOLVED="$cand"
    echo "Using existing remote path: ${RESOLVED}"
    break
  fi
done

if [[ -z "$RESOLVED" ]]; then
  RESOLVED="$REMOTE"
  echo "No existing path matched; will create ${RESOLVED}"
fi

# -u user,  (empty password) stops lftp from assuming anonymous → runner@host.
# mkdir -pf: Hostinger returns SSH_FX_FAILURE when the folder already exists.
# Do not put -p/-l in connect-program; lftp appends those itself.
lftp -u "${USER}," "sftp://${HOST}:${PORT}" <<EOF
set sftp:auto-confirm yes
set sftp:connect-program ssh -a -x -i ${KEY} -o IdentitiesOnly=yes -o PreferredAuthentications=publickey -o PasswordAuthentication=no -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=${HOME}/.ssh/known_hosts
set net:timeout 30
set net:max-retries 3
set cmd:fail-exit no
mkdir -pf ${RESOLVED}
cd ${RESOLVED}
pwd
set cmd:fail-exit yes
lcd ${LOCAL}
mirror -R --parallel=3 --exclude-glob .env --exclude-glob .git --exclude-glob .github
bye
EOF

echo "SFTP upload OK $LOCAL -> $REMOTE"
