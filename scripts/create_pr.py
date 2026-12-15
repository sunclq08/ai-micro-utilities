#!/usr/bin/env python3
"""Build and validate web utilities and their static site for GitHub pull requests."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


ARTIFACTS = ("index.html", "README.md")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

# Use the container's Node and Chromium, including on Alpine-based n8n images.
BROWSER_CHECK = r"""
const fs = require('node:fs');
const { chromium } = require('playwright-core');
const { html, commonJs } = JSON.parse(fs.readFileSync(0, 'utf8'));
const pageUrl = 'https://web-utility.invalid/';
const commonUrl = new URL('assets/common.js', pageUrl).href;
const tailwind = 'https://cdn.jsdelivr.net/npm/@tailwindcss/browser@4';

async function check() {
  const browser = await chromium.launch({
    executablePath: process.env.PR_CHROMIUM_PATH || undefined,
    chromiumSandbox: true,
    timeout: 12000,
  });
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', acceptDownloads: false });
    await context.routeWebSocket('**/*', (socket) => socket.close());
    await context.route('**/*', async (route) => {
      const request = route.request();
      if (request.resourceType() === 'document' && request.url() === pageUrl) {
        await route.fulfill({
          contentType: 'text/html; charset=utf-8',
          headers: { 'Content-Security-Policy': "default-src 'none'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'unsafe-inline'; img-src data: blob:; base-uri 'none'; form-action 'none'" },
          body: html,
        });
      } else if (request.resourceType() === 'script' && request.url() === commonUrl) {
        await route.fulfill({ contentType: 'application/javascript', body: commonJs });
      } else if (request.resourceType() === 'script' && request.url() === tailwind) {
        await route.fulfill({ contentType: 'application/javascript', body: '' });
      } else {
        await route.abort();
      }
    });
    const page = await context.newPage();
    const issues = [];
    page.on('pageerror', (error) => { if (issues.length < 10) issues.push(error.message); });
    await page.goto(pageUrl, { waitUntil: 'load', timeout: 8000 });
    await page.waitForTimeout(500);
    console.log(JSON.stringify(issues));
  } finally {
    await browser.close();
  }
}

check().catch((error) => { console.error(error.message); process.exitCode = 1; });
"""


class PipelineError(Exception):
    pass


def command(root, *args, data=None, env=None, allowed=(0,), timeout=60):
    settings = {
        **os.environ,
        "GH_PROMPT_DISABLED": "1",
        "GIT_TERMINAL_PROMPT": "0",
        **(env or {}),
    }
    try:
        result = subprocess.run(
            args, cwd=root, env=settings, input=data, capture_output=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PipelineError(f"Could not run {args[0]}: {error}") from error
    if result.returncode not in allowed:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise PipelineError(f"{args[0]} {args[1]} exited {result.returncode}: {detail[:1800]}")
    return result


def git(root, *args, **options):
    return command(root, "git", *args, **options).stdout.decode("utf-8").strip()


def completed_folders(root, topic):
    outputs = root / "outputs"
    if outputs.is_symlink():
        raise PipelineError("outputs must be a real directory.")
    if topic:
        folders = [outputs / topic]
    else:
        folders = sorted(outputs.iterdir()) if outputs.exists() else []
    ready = []
    for folder in folders:
        if not SLUG.fullmatch(folder.name) or len(folder.name) > 80:
            continue
        if folder.is_symlink() or not folder.is_dir():
            continue
        if all((folder / name).is_file() and not (folder / name).is_symlink() for name in ARTIFACTS):
            ready.append(folder)
    if topic and not ready:
        raise PipelineError(f"No completed output folder for {topic}.")
    return ready


def validate(root, files):
    try:
        import html5lib
    except ImportError as error:
        raise PipelineError("Install html5lib in the Python runtime used by n8n.") from error

    html = files["index.html"].decode("utf-8-sig")
    parser = html5lib.HTMLParser()
    document = parser.parse(html, scripting=True)
    if parser.errors:
        issues = [f"{line}:{column} {code}" for (line, column), code, _ in parser.errors[:10]]
        raise PipelineError("HTML syntax: " + "; ".join(issues))
    if not any(element.text and element.text.strip() for element in document.iter("{http://www.w3.org/1999/xhtml}script")):
        raise PipelineError("HTML needs an inline script to exercise the web utility.")
    if not files["README.md"].decode("utf-8-sig").strip():
        raise PipelineError("README.md is empty.")

    common_js = (root / "assets" / "common.js").read_text(encoding="utf-8")
    payload = json.dumps({"html": html, "commonJs": common_js}).encode("utf-8")
    response = command(root, "node", "-e", BROWSER_CHECK, data=payload, timeout=30)
    errors = json.loads(response.stdout)
    if errors:
        raise PipelineError("JavaScript runtime: " + "; ".join(errors))


def github_repo(remote):
    if "://" in remote:
        url = urlsplit(remote)
        host, repo_path = url.hostname, url.path
    else:
        match = re.fullmatch(r"(?:[^@]+@)?([A-Za-z0-9.-]+):/?(.+)", remote)
        if not match:
            raise PipelineError("Set origin to the HTTPS or SSH URL of the GitHub repository.")
        host, repo_path = match.groups()
    parts = repo_path.strip("/").removesuffix(".git").split("/")
    if not host or len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts):
        raise PipelineError("Origin must identify a GitHub owner and repository.")
    hostname = "github.com" if host.lower() == "ssh.github.com" else host.lower()
    return "/".join([hostname, *parts])


def fetch_head(root, branch):
    tracking_ref = f"refs/remotes/origin/{branch}"
    git(root, "fetch", "--no-tags", "--no-write-fetch-head", "origin", f"+refs/heads/{branch}:{tracking_ref}")
    return git(root, "rev-parse", "--verify", tracking_ref)


def repository(root):
    top = Path(git(root, "rev-parse", "--show-toplevel")).resolve()
    if top != root:
        raise PipelineError("The factory directory must be the root of the Git checkout.")
    origins = git(root, "config", "--get-all", "remote.origin.url", allowed=(0, 1)).splitlines()
    if not origins:
        raise PipelineError("Configure the GitHub repository as the Git origin remote.")
    selector = github_repo(origins[0])
    push_urls = git(root, "config", "--get-all", "remote.origin.pushurl", allowed=(0, 1)).splitlines()
    if any(github_repo(url).lower() != selector.lower() for url in origins[1:] + push_urls):
        raise PipelineError("The fetch and push URLs of origin must target the same GitHub repository.")
    result = command(root, "gh", "repo", "view", selector, "--json", "defaultBranchRef")
    default_branch = (json.loads(result.stdout).get("defaultBranchRef") or {}).get("name")
    if not default_branch:
        raise PipelineError("The GitHub repository needs a default branch with an initial commit.")
    return selector, default_branch, fetch_head(root, default_branch)


def build_distribution(root, revision, artifacts):
    """Build from the output pages that will be present in this PR's tree."""
    pages = {}
    build_paths = (
        "assets/common.js",
        "assets/rd-month-close-actual-sample.csv",
        "assets/rd-month-close-plan-sample.csv",
        "assets/month-close-csv-free-preview-ko.pdf",
        "assets/rd-month-close-actual-sample.csv",
        "assets/rd-month-close-multi-month-sample.csv",
        "assets/rd-month-close-plan-sample.csv",
        "assets/rd-month-close-preview-calculator.csv",
        "assets/tool-shell.json",
        "scripts/build_site.py",
        "scripts/build_automation.py",
        "topics.json",
    )
    build_sources = {}
    tree = command(root, "git", "ls-tree", "-r", "-z", revision, "--", "outputs", "assets/automation", *build_paths).stdout
    for entry in filter(None, tree.split(b"\0")):
        metadata, raw_path = entry.split(b"\t", 1)
        mode, _, oid = metadata.split()
        relative = raw_path.decode("utf-8")
        if mode not in (b"100644", b"100755") or relative in artifacts:
            continue
        if relative in build_paths or re.fullmatch(r"assets/automation/[a-z-]+\.(?:css|js|csv)", relative):
            build_sources[relative] = command(root, "git", "cat-file", "blob", oid.decode("ascii")).stdout
            continue
        parts = relative.split("/")
        if len(parts) != 3 or parts[2] != "index.html" or parts[1].startswith("."):
            continue
        if "\\" in relative or Path(parts[1]).name != parts[1]:
            raise PipelineError(f"Invalid committed tool folder: {parts[1]}")
        pages[relative] = command(root, "git", "cat-file", "blob", oid.decode("ascii")).stdout
    pages.update({path: data for path, data in artifacts.items() if path.endswith("/index.html")})
    build_sources.update({path: artifacts[path] for path in build_paths if path in artifacts})
    for path in build_paths:
        if path not in build_sources and (root / path).is_file():
            build_sources[path] = (root / path).read_bytes()

    with TemporaryDirectory(prefix="web-utility-release-") as temp:
        build_root = Path(temp)
        for path, data in {**build_sources, **pages}.items():
            target = build_root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        command(root, sys.executable, "-X", "utf8", str(build_root / "scripts" / "build_site.py"))
        dist = {}
        for file in sorted((build_root / "dist").rglob("*")):
            if file.is_symlink():
                raise PipelineError("The static build contains a symlink.")
            if file.is_file():
                dist[file.relative_to(build_root).as_posix()] = file.read_bytes()
        if not {"dist/index.html", "dist/sitemap.xml", "dist/robots.txt", "dist/assets/common.js"} <= dist.keys():
            raise PipelineError("The static build is missing required dist files.")
        return dist


def tree_with_release(root, base, files):
    # Replace the generated site in a temporary index, including any stale paths.
    with TemporaryDirectory(prefix="web-utility-index-") as temp:
        index = {"GIT_INDEX_FILE": str(Path(temp) / "index")}
        git(root, "read-tree", base, env=index)
        old_dist = command(root, "git", "ls-files", "-z", "--", "dist", env=index).stdout
        if old_dist:
            git(root, "update-index", "--force-remove", "-z", "--stdin", data=old_dist, env=index)
        for path, data in files.items():
            blob = git(root, "hash-object", "-w", "--stdin", data=data)
            git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=index)
        return git(root, "write-tree", env=index)


def existing_pr(root, repo, branch):
    result = command(root, "gh", "pr", "list", "--repo", repo, "--head", branch,
                     "--state", "all", "--json", "headRefName,isCrossRepository,url")
    return next((pr["url"] for pr in json.loads(result.stdout)
                 if pr["headRefName"] == branch and not pr["isCrossRepository"]), None)


def push_topic(root, base, topic, files):
    branch = f"auto/{topic}"
    ref = f"refs/heads/{branch}"
    artifacts = {f"outputs/{topic}/{name}": data for name, data in files.items()}
    parent = base
    expected = ""
    if git(root, "ls-remote", "--heads", "origin", ref):
        parent = fetch_head(root, branch)
        expected = parent
        base = git(root, "merge-base", base, parent)
        if tree_with_release(root, parent, {}) != tree_with_release(root, base, artifacts):
            raise PipelineError(f"Remote branch {branch} differs from the validated artifacts.")

    dist = build_distribution(root, base, artifacts)
    tree = tree_with_release(root, base, {**artifacts, **dist})
    if tree == git(root, "rev-parse", f"{parent}^{{tree}}"):
        return branch
    commit = git(root, "commit-tree", tree, "-p", parent, "-m", f"Add {topic} web utility and static build")
    # An empty expected value permits branch creation only. A new commit on an
    # existing branch always extends the exact tip inspected above.
    git(root, "push", f"--force-with-lease={ref}:{expected}", "origin", f"{commit}:{ref}")
    return branch


def update_pr_dist(root, repo, number, topic):
    branch = f"auto/{topic}"
    details = command(root, "gh", "pr", "view", str(number), "--repo", repo, "--json",
                      "url,state,isCrossRepository,headRefName,headRefOid")
    pr = json.loads(details.stdout)
    if pr["state"] != "OPEN" or pr["isCrossRepository"] or pr["headRefName"] != branch:
        raise PipelineError(f"PR #{number} must be open on the same repository's {branch} branch.")
    head = fetch_head(root, branch)
    if head != pr["headRefOid"]:
        raise PipelineError(f"PR #{number} changed during inspection. Please retry.")
    files = {name: command(root, "git", "show", f"{head}:outputs/{topic}/{name}").stdout for name in ARTIFACTS}
    validate(root, files)
    dist = build_distribution(root, head, {})
    tree = tree_with_release(root, head, dist)
    if tree == git(root, "rev-parse", f"{head}^{{tree}}"):
        report("pr_dist_current", topic, url=pr["url"], commit=head)
        return
    commit = git(root, "commit-tree", tree, "-p", head, "-m", "Add Cloudflare Pages static distribution")
    ref = f"refs/heads/{branch}"
    git(root, "push", "origin", f"{commit}:{ref}")
    report("pr_updated", topic, url=pr["url"], commit=commit, dist_files=len(dist))


def create_pr(root, repo, default_branch, branch, topic):
    body = (f"Adds `outputs/{topic}/index.html`, `README.md`, and the generated static site in `dist/`.\n\n"
            "Cloudflare Pages can use `dist` as the build output directory with an empty build command.\n\n"
            "Automated checks passed for HTML syntax, JavaScript during initial page load, and the static hub build.\n")
    with TemporaryDirectory(prefix="web-utility-pr-") as temp:
        body_path = Path(temp) / "body.md"
        body_path.write_text(body, encoding="utf-8")
        result = command(root, "gh", "pr", "create", "--repo", repo, "--base", default_branch,
                         "--head", branch, "--title", f"Add {topic} web utility", "--body-file", str(body_path))
    return result.stdout.decode("utf-8").strip()


def report(status, topic=None, **details):
    output = sys.stderr if status == "failed" else sys.stdout
    print(json.dumps({"status": status, "topic": topic, **details}, ensure_ascii=False), file=output, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--topic", help="Inspect one outputs folder by its slug.")
    parser.add_argument("--check-only", action="store_true", help="Validate without Git or GitHub writes.")
    parser.add_argument("--update-pr", type=int, metavar="NUMBER", help="Refresh dist on an open PR for --topic.")
    args = parser.parse_args()
    if args.topic and (not SLUG.fullmatch(args.topic) or len(args.topic) > 80):
        parser.error("--topic needs a lowercase kebab-case slug of at most 80 characters")

    check_only = args.check_only or os.environ.get("FACTORY_ENABLE_GITHUB_PR") == "0"
    if args.update_pr is not None and (args.update_pr < 1 or not args.topic or check_only):
        parser.error("--update-pr needs a positive PR number, --topic, and PR mode enabled")
    root = args.root.resolve()
    try:
        if args.update_pr is not None:
            repo, _, _ = repository(root)
            update_pr_dist(root, repo, args.update_pr, args.topic)
            return 0
        folders = completed_folders(root, args.topic)
        if not folders:
            report("no_completed_outputs")
            return 0
        if not check_only:
            repo, default_branch, base = repository(root)
    except (OSError, PipelineError, ValueError) as error:
        report("failed", args.topic, error=str(error))
        return 1

    failed = False
    for folder in folders:
        topic = folder.name
        try:
            if not check_only:
                if git(root, "ls-tree", base, "--", f"outputs/{topic}"):
                    report("already_in_base", topic)
                    continue
                url = existing_pr(root, repo, f"auto/{topic}")
                if url:
                    report("already_has_pr", topic, url=url)
                    continue
            files = {name: (folder / name).read_bytes() for name in ARTIFACTS}
            validate(root, files)
            if check_only:
                builder = root / "scripts" / "build_site.py"
                command(root, sys.executable, "-X", "utf8", str(builder), "--root", str(root), "--check")
                report("validated", topic)
                continue
            branch = push_topic(root, base, topic, files)
            url = create_pr(root, repo, default_branch, branch, topic)
            report("pr_created", topic, url=url)
        except (OSError, PipelineError, ValueError) as error:
            report("failed", topic, error=str(error))
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
