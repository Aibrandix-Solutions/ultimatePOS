#!/usr/bin/env python3
"""Recursive SFTP upload using a key file (Hostinger nologin-safe)."""

import os
import socket
import sys
import time

import paramiko


SKIP_NAMES = {".env", ".git", ".github"}
KEY_PATH = "/tmp/pos_ssh_key"
CONNECT_TIMEOUT = 60
RETRIES = 2
HOSTINGER_PORT = 65002


def load_key(path: str):
    last_error = None
    for loader in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        try:
            return loader.from_private_key_file(path)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
    raise SystemExit(f"Could not load SSH private key at {path}: {last_error}")


def mkdir_p(sftp: paramiko.SFTPClient, remote_path: str) -> None:
    if remote_path in ("", ".", "/"):
        return
    parts = []
    current = remote_path.rstrip("/")
    while current not in ("", "/"):
        parts.append(current)
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    for directory in reversed(parts):
        try:
            sftp.stat(directory)
        except FileNotFoundError:
            sftp.mkdir(directory)


def upload(sftp: paramiko.SFTPClient, local_path: str, remote_path: str) -> None:
    name = os.path.basename(local_path)
    if name in SKIP_NAMES:
        print(f"skip {remote_path}")
        return
    if os.path.isdir(local_path):
        mkdir_p(sftp, remote_path)
        for child in os.listdir(local_path):
            upload(
                sftp,
                os.path.join(local_path, child),
                f"{remote_path}/{child}",
            )
        return
    remote_dir = os.path.dirname(remote_path)
    if remote_dir:
        mkdir_p(sftp, remote_dir)
    sftp.put(local_path, remote_path)


def validate_host(host: str) -> None:
    lowered = host.lower().strip()
    if lowered.startswith("http://") or lowered.startswith("https://"):
        raise SystemExit(
            "POS_SSH_HOST must be the SSH IP from hPanel → Advanced → SSH Access, "
            "not a website URL (no http/https)."
        )
    if "hostingersite.com" in lowered:
        raise SystemExit(
            "POS_SSH_HOST is the website hostname (*.hostingersite.com). "
            "That IP does not accept SSH/SFTP and GitHub will time out. "
            "Set POS_SSH_HOST to the SSH IP shown in hPanel → Advanced → SSH Access."
        )


def targets(host: str, port: int) -> list[tuple[str, int, int]]:
    """Return (ip, port, family) candidates."""
    seen = []
    out = []
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            infos = socket.getaddrinfo(host, port, family, socket.SOCK_STREAM)
        except socket.gaierror:
            continue
        for info in infos:
            ip = info[4][0]
            key = (ip, port, family)
            if key not in seen:
                seen.append(key)
                out.append(key)
    if not out:
        raise SystemExit(f"Could not resolve POS_SSH_HOST for port {port}")
    return out


def open_sftp(host: str, port: int, user: str, pkey) -> tuple[paramiko.Transport, paramiko.SFTPClient]:
    last_error = None
    for ip, try_port, family in targets(host, port):
        for attempt in range(1, RETRIES + 1):
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(CONNECT_TIMEOUT)
            try:
                fam = "IPv4" if family == socket.AF_INET else "IPv6"
                print(f"TCP {fam} attempt {attempt}/{RETRIES} port={try_port}")
                sock.connect((ip, try_port))
                transport = paramiko.Transport(sock)
                transport.banner_timeout = CONNECT_TIMEOUT
                transport.auth_timeout = CONNECT_TIMEOUT
                transport.connect(username=user, pkey=pkey)
                sftp = paramiko.SFTPClient.from_transport(transport)
                if sftp is None:
                    transport.close()
                    raise RuntimeError("SFTP client was not created")
                return transport, sftp
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                print(f"Connect failed: {exc}")
                try:
                    sock.close()
                except Exception:
                    pass
            if attempt < RETRIES:
                time.sleep(2)

    raise SystemExit(
        "Unable to open SFTP: {0}. "
        "POS_SSH_HOST must be the SSH IP from hPanel (not the website domain). "
        "POS_SSH_PORT must be the SSH port (Hostinger shared is usually 65002, not 22).".format(
            last_error
        )
    )


def main() -> int:
    host = (os.environ.get("SSH_HOST") or "").strip()
    user = (os.environ.get("SSH_USER") or "").strip()
    port_raw = (os.environ.get("SSH_PORT") or "").strip()
    local_dir = os.environ["LOCAL_DIR"].rstrip("/")
    remote_dir = os.environ["REMOTE_DIR"].rstrip("/")

    if not host or not user:
        raise SystemExit("POS_SSH_HOST and POS_SSH_USER are required")
    validate_host(host)
    if not os.path.isdir(local_dir):
        raise SystemExit(f"Local directory missing: {local_dir}")

    if port_raw:
        port = int(port_raw)
    else:
        port = HOSTINGER_PORT
        print("POS_SSH_PORT is empty; defaulting to 65002")

    if port == 22:
        print("WARNING: POS_SSH_PORT is 22. Hostinger shared SSH/SFTP is usually 65002.")

    pkey = load_key(KEY_PATH)
    ports = [port]
    if port != HOSTINGER_PORT:
        ports.append(HOSTINGER_PORT)

    transport = None
    sftp = None
    last_error = None
    for try_port in ports:
        print(f"Connecting SFTP user={user} port={try_port} -> {remote_dir}")
        try:
            transport, sftp = open_sftp(host, try_port, user, pkey)
            break
        except SystemExit as exc:
            last_error = exc
            print(str(exc))
    if sftp is None or transport is None:
        raise SystemExit(last_error or "Unable to open SFTP")
    try:
        print("cwd:", sftp.getcwd() or sftp.normalize("."))
        mkdir_p(sftp, remote_dir)
        for name in os.listdir(local_dir):
            upload(sftp, os.path.join(local_dir, name), f"{remote_dir}/{name}")
        sftp.close()
    finally:
        transport.close()

    print(f"SFTP upload OK {local_dir} -> {remote_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
