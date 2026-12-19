#!/usr/bin/env python3
"""Recursive SFTP upload using a key file (Hostinger nologin-safe)."""

import os
import socket
import sys
import time

import paramiko


SKIP_NAMES = {".env", ".git", ".github"}
KEY_PATH = "/tmp/pos_ssh_key"
CONNECT_TIMEOUT = 30
RETRIES = 3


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


def ipv4_addresses(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    seen = []
    for info in infos:
        ip = info[4][0]
        if ip not in seen:
            seen.append(ip)
    if not seen:
        raise SystemExit(f"No IPv4 address found for {host}")
    return seen


def open_sftp(host: str, port: int, user: str, pkey) -> tuple[paramiko.Transport, paramiko.SFTPClient]:
    last_error = None
    ips = ipv4_addresses(host, port)
    print(f"Resolved IPv4: {', '.join(ips)}  port={port}")

    for attempt in range(1, RETRIES + 1):
        for ip in ips:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(CONNECT_TIMEOUT)
            try:
                print(f"TCP connect attempt {attempt}/{RETRIES} -> {ip}:{port}")
                sock.connect((ip, port))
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
            time.sleep(3)

    raise SystemExit(f"Unable to open SFTP after {RETRIES} attempts: {last_error}")


def main() -> int:
    host = (os.environ.get("SSH_HOST") or "").strip()
    user = (os.environ.get("SSH_USER") or "").strip()
    port_raw = (os.environ.get("SSH_PORT") or "").strip()
    port = int(port_raw) if port_raw else 22
    local_dir = os.environ["LOCAL_DIR"].rstrip("/")
    remote_dir = os.environ["REMOTE_DIR"].rstrip("/")

    if not host or not user:
        raise SystemExit("SSH_HOST and SSH_USER are required")
    if not os.path.isdir(local_dir):
        raise SystemExit(f"Local directory missing: {local_dir}")
    if port == 22:
        print("WARNING: SSH_PORT is 22. Hostinger shared SSH/SFTP is usually 65002.")

    pkey = load_key(KEY_PATH)
    ports = [port]
    if port == 22:
        ports.append(65002)

    transport = None
    sftp = None
    last_error = None
    for try_port in ports:
        print(f"Connecting SFTP user={user} host={host} port={try_port} -> {remote_dir}")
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
