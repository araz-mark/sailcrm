"""Delivery of a built site to a cPanel document root.

cPanel hosts plain files: no Python, no build step. Two targets are supported:

* :class:`LocalDeployer` — copy into a folder (bind mount, staging dir, USB).
* :class:`SftpDeployer` — SFTP to `public_html/`, uploading only changed files.

Remote pruning is opt-in: cPanel tends to own files we do not build
(`.well-known/`, cPanel-generated redirects), so deletions are never implicit.
"""

from __future__ import annotations

import os
import posixpath
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .manifest import MANIFEST_NAME, file_digest, read_manifest


@dataclass
class DeployPlan:
    upload: list[str] = field(default_factory=list)
    delete: list[str] = field(default_factory=list)
    unchanged: int = 0

    @property
    def total(self) -> int:
        return len(self.upload) + len(self.delete)

    def describe(self) -> str:
        return (
            f"{len(self.upload)} to upload, {len(self.delete)} to delete, "
            f"{self.unchanged} unchanged"
        )


def build_plan(
    local: dict[str, Any], remote: dict[str, Any], *, prune: bool = False
) -> DeployPlan:
    """Diff two manifests. Falls back to "upload everything" with no remote."""
    local_files: dict[str, Any] = local.get("files", {})
    remote_files: dict[str, Any] = remote.get("files", {})
    if not remote_files:
        return DeployPlan(upload=sorted(local_files))

    upload = [
        rel
        for rel, meta in local_files.items()
        if remote_files.get(rel, {}).get("sha256") != meta["sha256"]
    ]
    unchanged = len(local_files) - len(upload)
    delete = (
        sorted(set(remote_files) - set(local_files))
        if prune
        else []
    )
    return DeployPlan(upload=upload, delete=delete, unchanged=unchanged)


class LocalDeployer:
    """Copy `dist/` into another directory, optionally applying a diff."""

    def __init__(self, target: Path | str, *, prune: bool = False) -> None:
        self.target = Path(target).resolve()
        self.prune = prune

    def read_manifest(self) -> dict[str, Any]:
        return read_manifest(self.target)

    def deploy(self, dist: Path | str) -> DeployPlan:
        dist = Path(dist).resolve()
        plan = build_plan(read_manifest(dist), self.read_manifest(), prune=self.prune)
        self.target.mkdir(parents=True, exist_ok=True)
        for rel in plan.upload:
            destination = self.target / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dist / rel, destination)
        for rel in plan.delete:
            target = self.target / rel
            if target.is_file():
                target.unlink()
        return plan


class SftpDeployer:
    """Upload to cPanel over SFTP using a key (preferred) or a password."""

    def __init__(
        self,
        host: str,
        username: str,
        *,
        password: str | None = None,
        key_path: str | None = None,
        port: int = 22,
        remote_root: str = "public_html",
        prune: bool = False,
    ) -> None:
        self.host = host
        self.username = username
        self.password = password
        self.key_path = key_path
        self.port = port
        self.remote_root = remote_root.strip("/")
        self.prune = prune

    @classmethod
    def from_env(cls) -> "SftpDeployer":
        required = ("SITE_DEPLOY_HOST", "SITE_DEPLOY_USER")
        missing = [name for name in required if not os.getenv(name)]
        if missing:
            raise RuntimeError(f"missing deploy settings: {', '.join(missing)}")
        return cls(
            host=os.environ["SITE_DEPLOY_HOST"],
            username=os.environ["SITE_DEPLOY_USER"],
            password=os.getenv("SITE_DEPLOY_PASSWORD"),
            key_path=os.getenv("SITE_DEPLOY_KEY"),
            port=int(os.getenv("SITE_DEPLOY_PORT", "22")),
            remote_root=os.getenv("SITE_DEPLOY_ROOT", "public_html"),
            prune=os.getenv("SITE_DEPLOY_PRUNE", "").lower() in {"1", "true", "yes"},
        )

    # ------------------------------------------------------------- internals

    def _connect(self):
        try:
            import paramiko
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise RuntimeError(
                "paramiko is required for SFTP deploys (pip install paramiko)"
            ) from exc

        client = paramiko.SSHClient()
        client.load_system_host_keys()
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.connect(
            self.host,
            port=self.port,
            username=self.username,
            password=self.password,
            key_filename=self.key_path,
            timeout=30,
        )
        return client

    def _ensure_dir(self, sftp, path: str) -> None:
        parts = path.split("/")
        current = ""
        for part in parts:
            current = posixpath.join(current, part) if current else part
            try:
                sftp.stat(current)
            except OSError:
                sftp.mkdir(current)

    def _remote_path(self, rel: str) -> str:
        return posixpath.join(self.remote_root, rel.replace("\\", "/"))

    def read_manifest(self) -> dict[str, Any]:
        """Read the deployed manifest; an unreachable host means a full upload."""
        client = self._connect()
        try:
            sftp = client.open_sftp()
            try:
                with sftp.open(self._remote_path(MANIFEST_NAME), "r") as handle:
                    import json

                    return json.loads(handle.read().decode("utf-8"))
            except OSError:
                return {}
            finally:
                sftp.close()
        finally:
            client.close()

    def deploy(self, dist: Path | str, *, dry_run: bool = False) -> DeployPlan:
        dist = Path(dist).resolve()
        if dry_run:
            return build_plan(read_manifest(dist), self.read_manifest(), prune=self.prune)

        plan = build_plan(read_manifest(dist), self.read_manifest(), prune=self.prune)
        client = self._connect()
        try:
            sftp = client.open_sftp()
            try:
                self._ensure_dir(sftp, self.remote_root)
                for rel in plan.upload:
                    remote = self._remote_path(rel)
                    self._ensure_dir(sftp, posixpath.dirname(remote))
                    sftp.put(str(dist / rel), remote)
                for rel in plan.delete:
                    sftp.remove(self._remote_path(rel))
            finally:
                sftp.close()
        finally:
            client.close()
        return plan


def verify(dist: Path | str) -> list[str]:
    """Sanity-check the built tree before it goes near production."""
    dist = Path(dist)
    problems: list[str] = []
    for required in ("index.html", "404.html", "sitemap.xml", "robots.txt", ".htaccess"):
        if not (dist / required).exists():
            problems.append(f"missing generated file: {required}")
    manifest = read_manifest(dist)
    for rel, meta in manifest.get("files", {}).items():
        if not (dist / rel).exists():
            problems.append(f"manifest lists a missing file: {rel}")
        elif file_digest(dist / rel) != meta["sha256"]:
            problems.append(f"checksum mismatch: {rel}")
    return problems
