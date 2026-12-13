#!/usr/bin/env python3
"""Build — and optionally publish — the plain-HTML marketing site.

The production host is cPanel/Apache and runs nothing: this script renders the
Jinja2 sources into ``website/dist/`` and the deployers upload only the files
whose checksum changed. The same renderer is used by the CMS publish worker.

Usage (from the repo root):

    python backend/scripts/build_site.py                  # build website/dist
    python backend/scripts/build_site.py --check          # render + lint, no writes
    python backend/scripts/build_site.py --serve          # build, then preview :8090
    python backend/scripts/build_site.py --deploy local --target ../cpanel-preview
    python backend/scripts/build_site.py --deploy sftp --dry-run

SFTP settings come from SITE_DEPLOY_HOST, SITE_DEPLOY_USER and
SITE_DEPLOY_PASSWORD or SITE_DEPLOY_KEY (see libs/sitebuild/deploy.py).

Exit codes: 0 success, 1 build/lint/deploy failure, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import socketserver
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from backend.libs.sitebuild.deploy import (  # noqa: E402
    LocalDeployer,
    SftpDeployer,
    verify,
)
from backend.libs.sitebuild.renderer import SiteBuilder  # noqa: E402

DEFAULT_SOURCE = _PROJECT_ROOT / "website"


def _serve(directory: Path, port: int) -> None:
    """Preview the built tree the way Apache will serve it."""

    class Handler(http.server.SimpleHTTPRequestHandler):
        extensions_map = {
            **http.server.SimpleHTTPRequestHandler.extensions_map,
            ".webmanifest": "application/manifest+json",
            ".webp": "image/webp",
            ".svg": "image/svg+xml",
        }

        def log_message(self, fmt: str, *args: object) -> None:  # noqa: A002
            print(f"  {args[0]} {args[1]}")

    handler = functools.partial(Handler, directory=str(directory))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"preview: http://127.0.0.1:{port}/  (ctrl+c to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the SIAL marketing site.")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE), help="website/ root")
    parser.add_argument("--out", default=None, help="output dir (default website/dist)")
    parser.add_argument("--check", action="store_true", help="render and lint only")
    parser.add_argument("--serve", action="store_true", help="serve dist after building")
    parser.add_argument("--port", type=int, default=8090, help="preview port")
    parser.add_argument(
        "--deploy", choices=["none", "local", "sftp"], default="none", help="publish target"
    )
    parser.add_argument("--target", default=None, help="target dir for --deploy local")
    parser.add_argument("--dry-run", action="store_true", help="report the deploy diff only")
    parser.add_argument(
        "--allow-lint-failures",
        action="store_true",
        help="write output even when the link lint reports problems",
    )
    args = parser.parse_args(argv)

    source = Path(args.source).resolve()
    if not (source / "data" / "site.json").exists():
        parser.error(f"not a site source directory: {source}")

    builder = SiteBuilder(source, args.out)

    if args.check:
        problems = builder.lint()
        print(
            f"rendered {len(builder.seo)} pages (+{len(builder.posts)} blog post(s)); "
            f"{len(problems)} lint problem(s)"
        )
        for problem in problems:
            print(f"  - {problem}")
        return 1 if problems else 0

    problems = builder.lint()
    if problems and not args.allow_lint_failures:
        print(f"refusing to write: {len(problems)} lint problem(s)")
        for problem in problems[:40]:
            print(f"  - {problem}")
        return 1

    manifest = builder.build()
    # site pages + the /blog/ archive + one page per article
    pages = len(builder.seo) + 1 + len(builder.posts)
    print(
        f"built {pages} pages into {builder.out} "
        f"({len(manifest['files'])} files, assets v={builder.asset_version}, "
        f"build {builder.build_stamp})"
    )

    integrity = verify(builder.out)
    if integrity:
        print("integrity problems:")
        for problem in integrity:
            print(f"  - {problem}")
        return 1

    if args.deploy != "none":
        if args.deploy == "local":
            if not args.target:
                parser.error("--deploy local requires --target")
            deployer = LocalDeployer(args.target)
        else:
            deployer = SftpDeployer.from_env()

        if args.dry_run:
            from backend.libs.sitebuild.deploy import build_plan
            from backend.libs.sitebuild.manifest import read_manifest

            plan = build_plan(
                read_manifest(builder.out), deployer.read_manifest(), prune=False
            )
            print(f"would deploy: {plan.describe()}")
            for rel in plan.upload[:40]:
                print(f"  + {rel}")
            return 0

        plan = deployer.deploy(builder.out)
        print(f"deployed: {plan.describe()}")

    if args.serve:
        _serve(builder.out, args.port)

    return 0


if __name__ == "__main__":
    sys.exit(main())
