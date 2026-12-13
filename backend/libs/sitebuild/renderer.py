"""Renders the public site from `website/` sources into a deployable `dist/`.

Design notes
------------
* Output is directory-style (`about/index.html`) so clean URLs are native to
  Apache/cPanel and nginx with no `mod_rewrite` dependency.
* Every asset and link is root-relative (`/assets/...`, `/about/`), which is what
  makes directory-style output safe.
* The same class renders CMS blog posts, so the marketing pages and the blog
  share one `base.html`, one header and one footer.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jinja2 import ChoiceLoader, Environment, FileSystemLoader

from .minify import minify_css, minify_js

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
# The booking service owns both booking documents: the questionnaire, which it
# validates answers against at runtime, and the sector/profession vocabulary the
# page renders from. Keeping them under `backend/` is what makes the API image
# self-contained; `website/Dockerfile` copies them for the site build, whose
# build context is the repo root.
BOOKING_DOMAIN_DIR = (
    Path(__file__).resolve().parents[2] / "services" / "booking" / "src" / "domain"
)
BOOKING_FORM_PATH = BOOKING_DOMAIN_DIR / "booking_form.json"
BOOKING_CATALOG_PATH = BOOKING_DOMAIN_DIR / "booking.json"

HTML_URL_RE = re.compile(r"/index\.html|/([a-z0-9][a-z0-9-]*)\.html")
ASSET_REF_RE = re.compile(r'(?:href|src)="(?:assets/|[a-z0-9-]+\.html)')
NO_EXT_RE = re.compile(r'(?:href|src)="/([a-z0-9][a-z0-9-]*)"')
# The home page is `/` and nothing else. A link written as `/index.html` works
# only on the host that serves the file, splits the home page across two URLs and
# undoes the canonical tag on it, so it is a build error rather than a style nit.
INDEX_HTML_REF_RE = re.compile(r'(?:href|action)="[^"]*?/index\.html(?:[?#][^"]*)?"')
HREF_RE = re.compile(r'href="([^"]*)"')
ID_ATTR_RE = re.compile(r'\sid="([^"]+)"')
# Directory URL, which is the only shape this site owns: `/` or `/a/` or `/a/b/`.
# Dotted paths (assets, sitemap.xml) and query strings fall outside the build's
# knowledge, so they are left alone rather than guessed at.
DIR_URL_RE = re.compile(r"^/(?:[a-z0-9][a-z0-9-]*/)*$")


def _load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        if default is not None:
            return default
        raise FileNotFoundError(f"missing required data file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def clean_html_urls(value: Any, site_url: str) -> Any:
    """Rewrite legacy `/page.html` URLs (incl. inside JSON-LD) to `/page/`."""

    def replace(match: re.Match[str]) -> str:
        slug = match.group(1)
        return f"{site_url}/" if not slug else f"{site_url}/{slug}/"

    if isinstance(value, str):
        return re.sub(re.escape(site_url) + HTML_URL_RE.pattern, replace, value)
    if isinstance(value, list):
        return [clean_html_urls(item, site_url) for item in value]
    if isinstance(value, dict):
        return {key: clean_html_urls(item, site_url) for key, item in value.items()}
    return value


class SiteBuilder:
    """Turns `website/` (pages, data, assets) into a `dist/` folder."""

    def __init__(self, source: Path | str, out: Path | str | None = None) -> None:
        self.source = Path(source).resolve()
        self.out = Path(out).resolve() if out else self.source / "dist"

        self.site: dict[str, Any] = _load_json(self.source / "data" / "site.json")
        self._apply_api_override()
        self.nav: dict[str, Any] = _load_json(self.source / "data" / "nav.json")
        self.seo: dict[str, Any] = _load_json(self.source / "data" / "seo.json")
        # Booking wizard: the sector/profession vocabulary a page renders from.
        # One file feeds the modal on every page and, later, the /book-a-call/
        # page and the server-side validator, so the lists cannot drift apart.
        # Owned by the booking service (see BOOKING_CATALOG_PATH).
        self.booking: dict[str, Any] = _load_json(BOOKING_CATALOG_PATH)
        # Booking wizard step 4: the universal questions plus one section per
        # medical profession. Owned by the booking service rather than by the
        # site, because the same document drives the server-side answer
        # validator; the build only reads it (see BOOKING_FORM_PATH). Rendered
        # into the modal as JSON that booking.js turns into fields, so one file
        # decides what is asked and what is conditional.
        self.booking_questions: dict[str, Any] = _load_json(BOOKING_FORM_PATH)
        self.posts: list[dict[str, Any]] = _load_json(
            self.source / "data" / "blog.json", default=[]
        )
        # The published fee schedule behind /get-quote/. Site-owned rather than
        # service-owned: it is marketing copy, and the page has to render it
        # without the API being reachable. Baking it at build time is what keeps
        # the calculator free of a runtime request - see the file's own notes.
        self.pricing: dict[str, Any] = _load_json(
            self.source / "data" / "pricing.json", default={}
        )
        self.redirects: dict[str, str] = _load_json(
            self.source / "data" / "redirects.json", default={}
        )

        self.site_url = self.site["url"].rstrip("/")
        self.env = self._environment()
        self.minified = self._minified_assets()
        self.asset_version = self._asset_version()
        self.build_stamp = self._build_stamp()

    def _apply_api_override(self) -> None:
        """Point the intake forms at another API host without editing site.json.

        Production renders the real host, so the override is opt-in through
        SITE_API_BASE_URL (docker-compose sets it for the local :8080 stack).
        """

        base_url = os.environ.get("SITE_API_BASE_URL", "").strip()
        if not base_url:
            return

        api = dict(self.site.get("api") or {})
        api["base_url"] = base_url.rstrip("/")
        self.site["api"] = api

    # ---------------------------------------------------------------- setup

    def _environment(self) -> Environment:
        env = Environment(
            loader=ChoiceLoader(
                [
                    FileSystemLoader(str(TEMPLATES_DIR)),
                    FileSystemLoader(str(self.source)),
                ]
            ),
            autoescape=False,  # sources are authored HTML/JSON we control
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=True,
        )
        env.filters["ldjson"] = lambda value: json.dumps(
            value, indent=2, ensure_ascii=False
        )
        env.filters["human_date"] = _human_date
        return env

    def _minified_assets(self) -> dict[str, str]:
        """`dist/`-relative path -> minified content for every CSS/JS source.

        Sources stay readable in `website/assets/`; the build publishes
        `styles.min.css` / `<name>.min.js` and the templates link those. The
        expensive part of a page load is the stylesheet, so it is worth
        shipping the short version of it rather than 163 KB of indentation.
        """
        assets: dict[str, str] = {}
        for folder, suffix, minifier in (
            ("css", ".css", minify_css),
            ("js", ".js", minify_js),
        ):
            directory = self.source / "assets" / folder
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob(f"*{suffix}")):
                if path.stem.endswith(".min"):
                    continue
                text = path.read_text(encoding="utf-8")
                assets[f"assets/{folder}/{path.stem}.min{suffix}"] = minifier(text)
        return assets

    def _asset_version(self) -> str:
        """Hash of the bytes actually served, so a minifier change busts it."""
        digest = hashlib.sha256()
        for rel in sorted(self.minified):
            digest.update(rel.encode("utf-8"))
            digest.update(self.minified[rel].encode("utf-8"))
        return digest.hexdigest()[:10]

    def _build_stamp(self) -> str:
        """UTC stamp of this render, written into every page's ``<head>``.

        It answers "is the page I am looking at the build I just made" from
        view-source, without guessing at cached assets: ``build_site.py`` prints
        the same value. ``SITE_BUILD_STAMP`` overrides it so a release build can
        be pinned and reproduced byte for byte.
        """
        override = os.environ.get("SITE_BUILD_STAMP", "").strip()
        if override:
            return override
        return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def _globals(self, page: dict[str, Any]) -> dict[str, Any]:
        return {
            "site": self.site,
            "nav": self.nav,
            "booking": self.booking,
            "booking_questions": self.booking_questions,
            "pricing": self.pricing,
            "page": page,
            "asset_version": self.asset_version,
            "build_stamp": self.build_stamp,
            "build_year": self.site.get("build_year") or _this_year(),
            "announcement": self.site["announcement"],
        }

    # ------------------------------------------------------------ page facts

    def _facts(
        self,
        *,
        slug: str,
        path: str,
        title: str,
        description: str,
        nav_section: str,
        og_title: str | None = None,
        og_description: str | None = None,
        og_type: str = "website",
        robots: str | None = None,
        jsonld: list[dict[str, Any]] | None = None,
        data_page: str | None = None,
    ) -> dict[str, Any]:
        canonical = f"{self.site_url}{path}"
        return {
            "slug": slug,
            "path": path,
            "nav_section": nav_section,
            "data_page": data_page or ("home" if slug == "index" else slug),
            "title": title,
            "description": description,
            "canonical": canonical,
            "robots": self._robots(robots),
            "og_title": og_title or title,
            "og_description": og_description or description,
            "og_type": og_type,
            "og_locale": self.site["lang"].replace("-", "_"),
            "og_image": f"{self.site_url}{self.site['og_image']}",
            "og_image_alt": self.site.get("og_image_alt") or self.site["name"],
            "jsonld": clean_html_urls(jsonld or [], self.site_url),
        }

    def _robots(self, robots: str | None) -> str:
        """Resolve the robots meta value.

        `site.json` -> `noindex` is a whole-site staging switch: while it is on,
        every page (marketing, `/blog/` and CMS posts) emits `noindex,follow`
        so a preview host is never indexed. Titles, descriptions, OG tags and
        JSON-LD are untouched, so speed/accessibility checks still see the
        exact production markup. Turn it off for a production build.
        """
        if self.site.get("noindex"):
            return "noindex,follow"
        return robots or self.site["default_robots"]

    def page_facts(self, slug: str) -> dict[str, Any]:
        entry = self.seo[slug]
        return self._facts(
            slug=slug,
            path=entry["path"],
            title=entry["title"],
            description=entry["description"],
            nav_section=entry.get("nav_section", ""),
            og_title=entry.get("og_title"),
            og_description=entry.get("og_description"),
            og_type=entry.get("og_type", "website"),
            robots=entry.get("robots"),
            jsonld=entry.get("jsonld"),
        )

    def blog_index_facts(self, posts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        posts = self.posts if posts is None else posts
        return self._facts(
            slug="blog",
            path="/blog/",
            title="Insights &amp; guides for healthcare finances | SIAL Accountants",
            description=(
                "Practical guides on tax, NHS pensions, VAT and deadlines for GPs, "
                "consultants, dentists, opticians and pharmacists."
            ),
            nav_section="resources",
            robots=None if posts else "noindex,follow",
            data_page="blog",
        )

    def blog_post_facts(self, post: dict[str, Any]) -> dict[str, Any]:
        canonical = f"{self.site_url}/{post['slug']}/"
        image = post.get("image") or self.site["og_image"]
        jsonld = [
            {
                "@context": "https://schema.org",
                "@type": "BlogPosting",
                "headline": post["title"],
                "description": post.get("description", ""),
                "datePublished": post["date"],
                "dateModified": post.get("updated") or post["date"],
                "author": {"@type": "Person", "name": post.get("author", self.site["name"])},
                "publisher": {
                    "@type": "Organization",
                    "name": self.site["name"],
                    "logo": {
                        "@type": "ImageObject",
                        "url": f"{self.site_url}/assets/img/logo-sial.png",
                    },
                },
                "image": f"{self.site_url}{image}" if image.startswith("/") else image,
                "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
            },
            {
                "@context": "https://schema.org",
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{self.site_url}/"},
                    {"@type": "ListItem", "position": 2, "name": "Insights", "item": f"{self.site_url}/insights/"},
                    {"@type": "ListItem", "position": 3, "name": post["title"], "item": canonical},
                ],
            },
        ]
        return self._facts(
            slug=post["slug"],
            path=f"/{post['slug']}/",
            title=post.get("meta_title") or f"{post['title']} | SIAL Accountants",
            description=post.get("description", post.get("excerpt", "")),
            nav_section="resources",
            og_type="article",
            robots=post.get("robots"),
            jsonld=jsonld,
            data_page="blog-post",
        )

    # -------------------------------------------------------------- rendering

    def render_page(self, slug: str) -> str:
        template = self.env.get_template(f"pages/{slug}.html")
        return template.render(**self._globals(self.page_facts(slug)))

    def render_blog_index(self, posts: list[dict[str, Any]] | None = None) -> str:
        posts = self.posts if posts is None else posts
        template = self.env.get_template("blog/index.html")
        context = self._globals(self.blog_index_facts(posts))
        context["posts"] = sorted(posts, key=lambda post: post["date"], reverse=True)
        return template.render(**context)

    def render_blog_post(self, post: dict[str, Any]) -> str:
        template = self.env.get_template("blog/post.html")
        context = self._globals(self.blog_post_facts(post))
        context["post"] = post
        return template.render(**context)

    def output_rel(self, slug: str, path: str) -> str:
        if slug == "index":
            return "index.html"
        if slug == "404":
            return "404.html"
        return f"{path.strip('/')}/index.html"

    def render_site(self) -> dict[str, str]:
        """Render every page plus the generated text files (no disk writes)."""
        files: dict[str, str] = {}
        for slug in self.seo:
            entry = self.seo[slug]
            files[self.output_rel(slug, entry["path"])] = self.render_page(slug)

        files["blog/index.html"] = self.render_blog_index()
        for post in self.posts:
            files[f"{post['slug']}/index.html"] = self.render_blog_post(post)

        files[".htaccess"] = self.render_template("deploy/htaccess.j2", host=_bare_host(self.site_url))
        files["robots.txt"] = self.render_template("deploy/robots.txt.j2")
        files["site.webmanifest"] = self.render_template("deploy/webmanifest.j2")
        files["sitemap.xml"] = self.render_sitemap()
        return files

    def redirect_groups(self) -> list[dict[str, Any]]:
        """`data/redirects.json` flattened into ordered, status-tagged groups.

        The file is grouped by section so the generated `.htaccess` can carry a
        comment per group: `permanent` -> 301, `temporary` -> 302. Each entry is
        rendered as one exact-match rule (`^<path>/?$`, so the legacy URL works
        with and without its trailing slash), never as a prefix rule.
        """
        groups = [
            {"title": title, "status": 301, "entries": entries}
            for title, entries in (self.redirects.get("permanent") or {}).items()
        ]
        temporary = self.redirects.get("temporary") or {}
        if temporary:
            groups.append(
                {"title": "Temporary redirects", "status": 302, "entries": temporary}
            )
        for group in groups:
            for source, target in group["entries"].items():
                # `^<source>/?$` also matches `<source>/`, so a rule whose target
                # is its own trailing-slash form would redirect to itself forever.
                # The clean-URL rule already adds that slash, so such an entry is
                # always a mistake.
                if target.rstrip("/") == source.rstrip("/"):
                    raise ValueError(
                        f"data/redirects.json: {source!r} redirects to itself"
                    )
        return groups

    def render_template(self, name: str, **extra: Any) -> str:
        template = self.env.get_template(name)
        context = {
            "site": self.site,
            "nav": self.nav,
            "site_url": self.site_url,
            "asset_version": self.asset_version,
            "redirect_groups": self.redirect_groups(),
            "posts": self.posts,
        }
        context.update(extra)
        return template.render(**context)

    def render_sitemap(self) -> str:
        entries: list[dict[str, Any]] = []
        for slug, entry in self.seo.items():
            sitemap = entry.get("sitemap")
            if sitemap is False:
                continue
            entries.append(
                {
                    "loc": f"{self.site_url}{entry['path']}",
                    "changefreq": (sitemap or {}).get("changefreq", "monthly"),
                    "priority": (sitemap or {}).get("priority", 0.5),
                    "lastmod": None,
                }
            )
        if self.posts:
            entries.append(
                {
                    "loc": f"{self.site_url}/blog/",
                    "changefreq": "weekly",
                    "priority": 0.6,
                    "lastmod": None,
                }
            )
        for post in self.posts:
            entries.append(
                {
                    "loc": f"{self.site_url}/{post['slug']}/",
                    "changefreq": "yearly",
                    "priority": post.get("priority", 0.6),
                    "lastmod": post.get("updated") or post.get("date"),
                }
            )
        return self.render_template("deploy/sitemap.xml.j2", entries=entries)

    # ------------------------------------------------------------------ build

    def build(self) -> dict[str, Any]:
        files = self.render_site()
        self.out.mkdir(parents=True, exist_ok=True)

        for rel, content in files.items():
            target = self.out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")

        asset_source = self.source / "assets"
        if asset_source.is_dir():
            shutil.copytree(
                asset_source, self.out / "assets", dirs_exist_ok=True
            )

        # Publish the minified CSS/JS instead of the sources: a stale readable
        # copy in dist/ would still be uploaded by an incremental deploy.
        for rel, content in self.minified.items():
            target = self.out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
            source_name = rel.replace(".min.", ".")
            stale = self.out / source_name
            if stale.is_file():
                stale.unlink()

        from .manifest import build_manifest, write_manifest

        manifest = build_manifest(
            self.out,
            site_url=self.site_url,
            pages=sorted(self.seo) + ["blog"] + [p["slug"] for p in self.posts],
        )
        write_manifest(self.out, manifest)
        return manifest

    def lint(self, files: dict[str, str] | None = None) -> list[str]:
        """Fail fast on links the built site cannot honour.

        Four classes are caught, in the order they bite:
          1. a leftover relative `.html` path, extensionless link or `/index.html`
             link (the home page is `/`);
          2. a directory URL that no page, post or redirect produces — the
             `/foo/` a page links to but the build never writes;
          3. an `#anchor` with no matching `id` on the document it lands on,
             which is how a "read more" ends up going nowhere.

        Anchors are resolved against the *target* document, so `/faq/#prices`
        is checked against the FAQ page's ids rather than the linking page's.
        """
        files = files if files is not None else self.render_site()
        pages = {rel: body for rel, body in files.items() if rel.endswith(".html")}
        ids = {rel: set(ID_ATTR_RE.findall(body)) for rel, body in pages.items()}

        # Every URL the build answers, mapped to the file that answers it.
        routes: dict[str, str] = {"/": "index.html"}
        for slug, entry in self.seo.items():
            routes[entry["path"]] = self.output_rel(slug, entry["path"])
        routes["/blog/"] = "blog/index.html"
        for post in self.posts:
            routes[f"/{post['slug']}/"] = f"{post['slug']}/index.html"

        # Redirect-table invariants, checked against the URLs above before they
        # are extended with the redirect sources. Both failures are invisible to
        # the link checks and only show up in production: a rule whose source is
        # now a real page is answered by mod_alias before the file is served, so
        # the page disappears; a rule pointing at a page the build stopped making
        # is a 301 straight into a 404.
        served = {path.rstrip("/") for path in routes}
        problems: list[str] = []
        for group in self.redirect_groups():
            for source, target in group["entries"].items():
                if source.rstrip("/") in served:
                    problems.append(
                        f"redirect shadows a page the build now serves: {source}"
                    )
                if target.rstrip("/") not in served:
                    problems.append(
                        f"redirect destination is not built: {source} -> {target}"
                    )
                # The .htaccess rule is `^<source>/?$`, so a link written with the
                # trailing slash is answered too and must not fail the lint.
                routes.setdefault(source, routes.get(target, ""))
                routes.setdefault(f"{source}/", routes.get(target, ""))
        for rel, content in pages.items():
            for match in ASSET_REF_RE.finditer(content):
                problems.append(f"{rel}: legacy reference -> {match.group(0)}")
            for match in INDEX_HTML_REF_RE.finditer(content):
                problems.append(f"{rel}: /index.html link (home must be '/') -> {match.group(0)}")
            for match in NO_EXT_RE.finditer(content):
                problems.append(
                    f"{rel}: extensionless link (breaks directory URLs) -> {match.group(0)}"
                )
            for href in HREF_RE.findall(content):
                if href.startswith(("http://", "https://", "mailto:", "tel:", "javascript:")):
                    continue
                path, _, fragment = href.partition("#")
                if not path:
                    if fragment and fragment not in ids[rel]:
                        problems.append(f"{rel}: no such anchor on this page -> {href}")
                    continue
                if not DIR_URL_RE.match(path):
                    continue
                if path not in routes:
                    problems.append(f"{rel}: link to a page the build does not make -> {href}")
                    continue
                if fragment:
                    target = routes[path]
                    if target in ids and fragment not in ids[target]:
                        problems.append(f"{rel}: no such anchor on {path} -> {href}")
        return problems


def _human_date(value: str | None) -> str:
    """`2026-11-18` -> `18 November 2026` (portable across platforms)."""
    if not value:
        return ""
    from datetime import date as date_cls

    try:
        parsed = date_cls.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)
    return f"{parsed.day} {parsed.strftime('%B')} {parsed.year}"


def _bare_host(url: str) -> str:
    return url.split("://", 1)[-1].strip("/")


def _this_year() -> int:
    from datetime import date

    return date.today().year
