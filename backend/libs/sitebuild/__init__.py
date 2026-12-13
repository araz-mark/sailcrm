"""Static-site build engine shared by local/CI builds and the CMS publish worker.

The public website is plain HTML served by Apache on cPanel. Nothing runs on the
host: pages are rendered here (Jinja2) and uploaded as files.
"""

from __future__ import annotations

from .deploy import DeployPlan, LocalDeployer, SftpDeployer, build_plan
from .manifest import build_manifest, read_manifest, write_manifest
from .renderer import SiteBuilder

__all__ = [
    "DeployPlan",
    "LocalDeployer",
    "SftpDeployer",
    "SiteBuilder",
    "build_manifest",
    "build_plan",
    "read_manifest",
    "write_manifest",
]
