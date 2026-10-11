#!/usr/bin/env python
"""Turn a fresh clone of the starter into a new project.

    python scripts/init_project.py --name "Acme Portal" --slug acme
    python scripts/init_project.py --name "Acme Portal" --slug acme --without sso --keep-example
    python scripts/init_project.py --name "Acme Portal" --slug acme --dry-run

Steps, each printed as it runs:

1. **Rename** — the project name and slug replace the starter's defaults in
   settings, compose, pyproject and the README.
2. **Remove optional modules** — the example app goes unless ``--keep-example``;
   ``--without workflows`` and ``--without sso`` remove those too. A module is
   removed by deleting its folder and every line carrying its
   ``# module:<name>`` marker, so nothing dangling is left in settings, URLs,
   the module list, the import-linter contracts, the Makefile or .env.example.
   Removing workflows also removes the example app (it depends on it).
3. **Write .env** — fresh SECRET_KEY, ENCRYPTION_KEYS and administrator password.
4. **Refresh generated files** — docs/schema.graphql (and the workflow catalogue).
5. **Reset git** — optional (``--reset-git``): a new repository with one commit.

The script deletes itself and the app template's starter-only notes at the end
unless ``--keep-script`` is given. Run it once, right after cloning.
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = ("workflows", "sso", "example")
MARKER_FILES = (
    "config/settings/base.py",
    "config/settings/development.py",
    "config/settings/testing.py",
    "config/urls.py",
    "config/modules.py",
    "pyproject.toml",
    "Makefile",
    ".env.example",
)
RENAMES = {
    "config/settings/base.py": [
        ('default="Django Starter"', 'default="{name_q}"'),
        ('default="starter"', 'default="{slug}"'),
    ],
    "docker-compose.yml": [(":-starter}", ":-{slug}}}")],
    "pyproject.toml": [('name = "django-starter"', 'name = "{slug}"')],
    ".env.example": [
        ('PROJECT_NAME="Django Starter"', 'PROJECT_NAME="{name}"'),
        ("PROJECT_SLUG=starter", "PROJECT_SLUG={slug}"),
        ('OAUTH_APP_NAME="Django Starter Web"', 'OAUTH_APP_NAME="{name} Web"'),
        ("no-reply@starter.local", "no-reply@{slug}.local"),
        ("5432/starter", "5432/{slug}"),
    ],
    "README.md": [("# Django Starter", "# {name}")],
}


class Init:
    def __init__(self, *, name: str, slug: str, without: set[str], dry_run: bool):
        self.name, self.slug, self.without, self.dry_run = name, slug, without, dry_run
        self.log: list[str] = []

    # ── helpers ──────────────────────────────────────────────────────────
    def say(self, message: str) -> None:
        print(("[dry-run] " if self.dry_run else "") + message)

    def write(self, path: Path, content: str) -> None:
        if not self.dry_run:
            path.write_text(content)

    def remove(self, path: Path) -> None:
        if not path.exists():
            return
        self.say(f"  - remove {path.relative_to(ROOT)}")
        if self.dry_run:
            return
        shutil.rmtree(path) if path.is_dir() else path.unlink()

    # ── steps ────────────────────────────────────────────────────────────
    def rename(self) -> None:
        self.say(f"1. Renaming to '{self.name}' (slug '{self.slug}')")
        values = {"name": self.name, "name_q": self.name.replace('"', '\\"'), "slug": self.slug}
        for relative, pairs in RENAMES.items():
            path = ROOT / relative
            if not path.exists():
                continue
            text = original = path.read_text()
            for old, new in pairs:
                text = text.replace(old, new.format(**values))
            if text != original:
                self.say(f"  - {relative}")
                self.write(path, text)

    def rename_deploy_files(self) -> None:
        """deploy/: the slug is in unit names, paths, the app user and nginx names."""
        deploy = ROOT / "deploy"
        if not deploy.exists() or self.slug == "starter":
            return
        for path in sorted(deploy.rglob("*")):
            if path.is_dir():
                continue
            text = path.read_text()
            renamed = re.sub(r"\bstarter(?=\b|_)", self.slug, text)
            target = path.with_name(path.name.replace("starter", self.slug))
            self.say(f"  - {path.relative_to(ROOT)}" + (f" → {target.name}" if target != path else ""))
            if self.dry_run:
                continue
            path.write_text(renamed)
            if target != path:
                path.rename(target)
        for relative in ("scripts/deploy.sh", "docs/DEPLOYMENT.md"):
            path = ROOT / relative
            if path.exists():
                self.write(path, re.sub(r"\bstarter(?=\b|_)", self.slug, path.read_text()))

    def remove_modules(self) -> None:
        if not self.without:
            self.say("2. Keeping every optional module")
            return
        self.say(f"2. Removing module(s): {', '.join(sorted(self.without))}")
        for module in sorted(self.without):
            self.remove(ROOT / "apps" / module)
        if "workflows" in self.without:
            self.remove(ROOT / "docs" / "WORKFLOW_CATALOGUE.md")
        markers = tuple(f"# module:{module}" for module in self.without)
        for relative in MARKER_FILES:
            path = ROOT / relative
            if not path.exists():
                continue
            kept = self._strip(path.read_text().splitlines(), markers, own_line=relative == ".env.example")
            text = "\n".join(kept) + "\n"
            if text != path.read_text():
                self.say(f"  - strip marked lines from {relative}")
                self.write(path, text)
        self._drop_references()
        self._tidy()

    def _tidy(self) -> None:
        """Let ruff drop any import a removed module left unused."""
        ruff = ROOT / "venv" / "bin" / "ruff"
        if ruff.exists() and not self.dry_run:
            subprocess.run([str(ruff), "check", "-q", "--fix", "config", "apps"], cwd=ROOT, check=False)  # noqa: S603
            subprocess.run([str(ruff), "format", "-q", "config", "apps"], cwd=ROOT, check=False)  # noqa: S603

    @staticmethod
    def _strip(lines: list[str], markers: tuple[str, ...], *, own_line: bool) -> list[str]:
        """Drop marked lines. In code a marker ends the line it applies to; in
        .env.example (where a value may carry no trailing comment) a marker is
        a comment line of its own that applies to the line after it."""
        kept: list[str] = []
        skip_next = False
        for line in lines:
            if skip_next:
                skip_next = False
                continue
            if own_line and line.strip() in markers:
                skip_next = True
                continue
            if not own_line and line.rstrip().endswith(markers):
                continue
            kept.append(line)
        return kept

    def _drop_references(self) -> None:
        """Mentions that are not line-marked: docs and the guard test's allow-list."""
        for relative in (
            "docs/ARCHITECTURE.md",
            "docs/ADDING_AN_APP.md",
            "docs/API.md",
            "README.md",
            "CLAUDE.md",
        ):
            path = ROOT / relative
            if path.exists() and any(f"apps/{m}/" in path.read_text() for m in self.without):
                self.say(f"  ! {relative} still mentions a removed module's files — edit it by hand")

    def write_env(self) -> None:
        self.say("3. Writing .env with fresh keys")
        if self.dry_run:
            return
        sys.path.insert(0, str(ROOT / "scripts"))
        from write_env import main as write_env_main

        write_env_main(["--project-name", self.name])
        env_path = ROOT / ".env"
        text = env_path.read_text().replace("PROJECT_SLUG=starter", f"PROJECT_SLUG={self.slug}")
        env_path.write_text(text)

    def refresh_generated(self) -> None:
        self.say("4. Refreshing generated files (schema snapshot, workflow catalogue)")
        if self.dry_run:
            return
        python = ROOT / "venv" / "bin" / "python"
        if not python.exists():
            self.say("  ! no venv yet — run `make venv` then `make schema` (and `make workflow-docs`)")
            return
        env = {"DJANGO_SETTINGS_MODULE": "config.settings.testing", "PATH": "/usr/bin:/bin:/usr/local/bin"}
        subprocess.run([str(python), "manage.py", "export_schema"], cwd=ROOT, env=env, check=False)  # noqa: S603
        if "workflows" not in self.without:
            subprocess.run([str(python), "manage.py", "sync_workflow_docs"], cwd=ROOT, env=env, check=False)  # noqa: S603

    def reset_git(self) -> None:
        self.say("5. Starting a new git history")
        if self.dry_run:
            return
        shutil.rmtree(ROOT / ".git", ignore_errors=True)
        for command in (
            ["git", "init", "-q", "-b", "main"],
            ["git", "add", "-A"],
            ["git", "commit", "-q", "-m", f"Initial commit: {self.name} (from the Django starter)"],
        ):
            subprocess.run(command, cwd=ROOT, check=True)  # noqa: S603

    def remove_self(self) -> None:
        self.say("6. Removing the init script (one-shot)")
        self.remove(ROOT / "scripts" / "init_project.py")


def valid_slug(value: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,39}", value):
        raise argparse.ArgumentTypeError("slug: lowercase letters, digits, - or _, 2–40 characters")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help='human name, e.g. "Acme Portal"')
    parser.add_argument("--slug", required=True, type=valid_slug, help="machine name, e.g. acme")
    parser.add_argument(
        "--without",
        action="append",
        default=[],
        choices=["workflows", "sso"],
        help="optional module to remove (repeatable)",
    )
    parser.add_argument(
        "--keep-example", action="store_true", help="keep the example app (removed by default)"
    )
    parser.add_argument(
        "--reset-git", action="store_true", help="replace the git history with one initial commit"
    )
    parser.add_argument("--keep-script", action="store_true", help="do not delete this script afterwards")
    parser.add_argument("--dry-run", action="store_true", help="show what would change")
    args = parser.parse_args(argv)

    if not (ROOT / "config" / "modules.py").exists():
        raise SystemExit("run this from a checkout of the starter (config/modules.py is missing)")

    without = set(args.without)
    if not args.keep_example or "workflows" in without:
        without.add("example")

    init = Init(name=args.name.strip(), slug=args.slug, without=without, dry_run=args.dry_run)
    init.rename()
    init.rename_deploy_files()
    init.remove_modules()
    init.write_env()
    init.refresh_generated()
    if args.reset_git:
        init.reset_git()
    if not args.keep_script:
        init.remove_self()
    print()
    print("Done. Next: make venv && make migrate && make seed && make run")
    print("Read docs/GETTING_STARTED.md, then `make app name=<your_first_app>`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
