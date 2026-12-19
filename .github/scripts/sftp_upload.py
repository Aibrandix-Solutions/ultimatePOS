#!/usr/bin/env python3
"""Recursive SFTP upload using a key file (Hostinger nologin-safe)."""

import os
import sys

import paramiko


SKIP_NAMES = {".env", ".git", ".github"}
KEY_PATH = "/tmp/ultimpos_key"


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


def main() -> int:
    host = os.environ["SSH_HOST"]
    port = int(os.environ.get("SSH_PORT") or "22")
    user = os.environ["SSH_USER"]
    local_dir = os.environ["LOCAL_DIR"].rstrip("/")
    remote_dir = os.environ["REMOTE_DIR"].rstrip("/")

    if not os.path.isdir(local_dir):
        raise SystemExit(f"Local directory missing: {local_dir}")

    pkey = load_key(KEY_PATH)
    print(f"Connecting SFTP {user}@{host}:{port} -> {remote_dir}")

    transport = paramiko.Transport((host, port))
    try:
        transport.connect(username=user, pkey=pkey)
        sftp = paramiko.SFTPClient.from_transport(transport)
        if sftp is None:
            raise SystemExit("SFTP client was not created")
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
