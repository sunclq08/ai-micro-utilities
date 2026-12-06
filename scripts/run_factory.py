#!/usr/bin/env python3
"""Run one utility job inside n8n, with durable checkpoints and PR reconciliation."""

import argparse
from contextlib import closing, contextmanager
from datetime import date, datetime
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import create_pr as github


MAX_ATTEMPTS = 3
KST = ZoneInfo('Asia/Seoul')
TERMINAL = {'published', 'rejected', 'pr_created', 'already_has_pr', 'validated_locally'}
RESERVED = re.compile(r'assets|con|prn|aux|nul|com[0-9]|lpt[0-9]')


def valid_slug(slug):
    return (isinstance(slug, str) and len(slug) <= 80 and github.SLUG.fullmatch(slug)
            and not RESERVED.fullmatch(slug))


def catalog(root):
    topics = json.loads((root / 'topics.json').read_text(encoding='utf-8-sig'))['topics']
    if not isinstance(topics, list):
        raise ValueError('topics.json must contain a topics array.')
    result = {}
    for item in topics:
        slug, title = item['slug'], item['title']
        features = item.get('features', [])
        status = item.get('status', 'pending')
        description, category = item.get('description', ''), item.get('category', '')
        if (not valid_slug(slug) or slug in result or not isinstance(title, str) or not title.strip()
                or not isinstance(description, str) or not isinstance(category, str)
                or not isinstance(features, list) or any(not isinstance(v, str) or not v.strip() for v in features)
                or status not in ('pending', 'completed')):
            raise ValueError(f'Invalid or repeated topic {slug!r}.')
        result[slug] = dict(slug=slug, title=title.strip(), description=description.strip(),
                            category=category.strip(), features=[v.strip() for v in features], status=status)
    return result


class Ledger:
    def __init__(self, db, execution):
        self.db = db
        self.execution = execution
        db.row_factory = sqlite3.Row
        db.executescript('''
            CREATE TABLE IF NOT EXISTS topics (
                slug TEXT PRIMARY KEY, state TEXT NOT NULL, stage TEXT NOT NULL,
                attempts INTEGER NOT NULL, execution_id TEXT, updated_at TEXT NOT NULL,
                pr_url TEXT, error TEXT, artifact TEXT
            );
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY, slug TEXT NOT NULL, state TEXT NOT NULL, stage TEXT NOT NULL,
                attempts INTEGER NOT NULL, execution_id TEXT, updated_at TEXT NOT NULL,
                pr_url TEXT, error TEXT
            );
        ''')

    def rows(self):
        return {row['slug']: row for row in self.db.execute('SELECT * FROM topics')}

    def record(self, slug, state, stage, attempts, *, url=None, error=None, artifact=None):
        event = (slug, state, stage, attempts, self.execution, datetime.now(KST).isoformat(), url, error)
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO topics VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', (*event, artifact))
            self.db.execute('''INSERT INTO history
                (slug, state, stage, attempts, execution_id, updated_at, pr_url, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)''', event)

    def history(self, slug):
        sql = 'SELECT * FROM history WHERE slug = ? ORDER BY id DESC LIMIT 100' if slug else (
            'SELECT * FROM history ORDER BY id DESC LIMIT 100')
        return [dict(row) for row in self.db.execute(sql, (slug,) if slug else ())]


@contextmanager
def run_lock(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / 'job.lock').open('ab') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def select_topic(topics, states, published, saved, mode):
    pending = [slug for slug, topic in topics.items()
               if topic['status'] == 'pending' and slug not in published
               and (slug not in states or (states[slug]['state'] not in TERMINAL
                                           and states[slug]['attempts'] < MAX_ATTEMPTS))]
    recoverable = [slug for slug in pending if slug in saved or (slug in states and states[slug]['artifact'])]
    if recoverable:
        return min(recoverable, key=lambda slug: states[slug]['updated_at'] if slug in states else '')
    if mode == 'retry' or not pending:
        return None
    interrupted = [slug for slug in pending if slug in states]
    if interrupted:
        return min(interrupted, key=lambda slug: states[slug]['updated_at'])
    local_day = (datetime.now(KST).date() - date(1970, 1, 1)).days
    return pending[local_day % len(pending)]


def post(url, payload, timeout):
    request = Request(url, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def render(root, operation, payload):
    return json.loads(github.command(root, 'node', str(root / 'scripts' / 'render_utility.cjs'),
                                    operation, data=json.dumps(payload).encode()).stdout)


def save_files(root, slug, files):
    output = root / 'outputs'
    output.mkdir(exist_ok=True)
    target = output / slug
    if output.is_symlink() or target.is_symlink():
        raise github.PipelineError('Output paths must be real directories.')
    if target.exists():
        github.completed_folders(root, slug)
        if any((target / name).read_bytes() != data for name, data in files.items()):
            raise github.PipelineError(f'Existing files for {slug} differ from the staged artifacts.')
        return
    with TemporaryDirectory(prefix='.building-', dir=output) as temp:
        stage = Path(temp) / 'output'
        stage.mkdir()
        for name, data in files.items():
            (stage / name).write_bytes(data)
        stage.rename(target)


def already_open(root, remote, slug):
    return github.existing_pr(root, remote[0], f'auto/{slug}') if remote else None


def publish(root, remote, slug, files):
    url = already_open(root, remote, slug)
    if url:
        return 'already_has_pr', url
    repo, default, base = remote
    branch = github.push_topic(root, base, slug, files)
    url = already_open(root, remote, slug)
    if url:
        return 'already_has_pr', url
    try:
        return 'pr_created', github.create_pr(root, repo, default, branch, slug)
    except github.PipelineError:
        # The GitHub request may have succeeded before the client got its response.
        url = already_open(root, remote, slug)
        if not url:
            raise
        return 'already_has_pr', url


def run_topic(root, ledger, mode, topic, topics, generated, published, saved, remote, previous):
    slug = topic['slug']
    attempts = previous['attempts'] if previous else 0
    artifact = previous['artifact'] if previous else None
    stage = 'reconcile'
    attempt_started = False
    try:
        url = already_open(root, remote, slug)
        if url:
            ledger.record(slug, 'already_has_pr', stage, attempts, url=url)
            github.report('already_has_pr', slug, url=url)
            return 0
        if slug in published or topic['status'] == 'completed':
            ledger.record(slug, 'published', stage, attempts)
            github.report('already_in_base', slug)
            return 0
        if mode == 'retry' and not artifact and slug not in saved:
            github.report('awaiting_scheduled_generation', slug)
            return 0

        attempts += 1
        attempt_started = True
        if not artifact and slug not in saved:
            stage = 'filter'
            ledger.record(slug, 'running', stage, attempts)
            verdict = post(os.environ['FACTORY_NPU_URL'], {
                'topic': {key: topic[key] for key in ('slug', 'title', 'description')},
                'generatedTopics': [dict(slug=other, title=topics.get(other, {}).get('title', other))
                                    for other in sorted(generated - {slug})],
            }, 15)
            if not isinstance(verdict, dict) or any(type(verdict.get(key)) is not bool for key in ('duplicate', 'suitable')):
                raise ValueError('NPU must return boolean duplicate and suitable fields.')
            if verdict['duplicate'] or not verdict['suitable']:
                reason = 'duplicate' if verdict['duplicate'] else 'unsuitable'
                ledger.record(slug, 'rejected', stage, attempts, error=reason)
                github.report('rejected', slug, reason=reason)
                return 0
            stage = 'generate'
            ledger.record(slug, 'running', stage, attempts)
            request = render(root, 'prepare', topic)
            result = post(os.environ['FACTORY_OLLAMA_URL'].rstrip('/') + '/api/generate', request['ollamaRequest'], 480)
            stage = 'render'
            ledger.record(slug, 'running', stage, attempts)
            shell = json.loads((root / 'assets' / 'tool-shell.json').read_text(encoding='utf-8-sig'))
            artifact = json.dumps(render(root, 'render', dict(result=result, shell=shell, tailwindUrl=request['tailwindUrl'])))

        stage = 'validate'
        ledger.record(slug, 'running', stage, attempts, artifact=artifact)
        if artifact:
            files = {name: value.encode() for name, value in json.loads(artifact).items()}
        else:
            folder, = github.completed_folders(root, slug)
            files = {name: (folder / name).read_bytes() for name in github.ARTIFACTS}
        try:
            github.validate(root, files)
        except (UnicodeError, github.PipelineError) as error:
            if isinstance(error, UnicodeError) or str(error).startswith((
                    'HTML syntax:', 'JavaScript runtime:', 'HTML needs', 'README.md is empty.')):
                artifact = None
            raise

        stage = 'save'
        ledger.record(slug, 'running', stage, attempts, artifact=artifact)
        save_files(root, slug, files)
        stage = 'build'
        ledger.record(slug, 'running', stage, attempts, artifact=artifact)
        github.command(root, sys.executable, '-X', 'utf8', str(root / 'scripts' / 'build_site.py'))
        if remote:
            stage = 'pr'
            ledger.record(slug, 'running', stage, attempts, artifact=artifact)
            status, url = publish(root, remote, slug, files)
        else:
            status, url = 'validated_locally', None
        ledger.record(slug, status, stage, attempts, url=url)
        github.report(status, slug, **({'url': url} if url else {}))
        return 0
    except (OSError, ValueError, KeyError, github.PipelineError) as error:
        detail = str(error)[:1500]
        ledger.record(slug, 'failed', stage, attempts + int(not attempt_started), error=detail, artifact=artifact)
        github.report('failed', slug, stage=stage, error=detail)
        return 1


def job(root, ledger, mode, requested, enabled):
    topics = catalog(root)
    states = ledger.rows()
    remote = github.repository(root) if enabled else None
    published = set()
    if remote:
        paths = github.git(root, 'ls-tree', '-r', '--name-only', remote[2], '--', 'outputs').splitlines()
        published = {path.split('/')[1] for path in paths if re.fullmatch(r'outputs/[^/]+/index\.html', path)}
    folders = github.completed_folders(root, None)
    saved = {folder.name for folder in folders}
    for slug, topic in topics.items():
        if (slug in published or topic['status'] == 'completed') and slug not in states:
            ledger.record(slug, 'published', 'reconcile', 0)
    if requested and requested not in topics:
        raise ValueError(f'Topic {requested} is missing from topics.json.')
    # A completed dry run is eligible for publication when PR mode is enabled later.
    if enabled:
        states = {slug: row for slug, row in states.items() if row['state'] != 'validated_locally'}
    slug = requested or select_topic(topics, states, published, saved, mode)
    if not slug:
        github.report('no_saved_retry' if mode == 'retry' else 'no_eligible_topic')
        return 0
    generated = saved | published
    return run_topic(root, ledger, mode, topics[slug], topics, generated, published, saved, remote, states.get(slug))


def requeue(ledger, slug):
    row = ledger.rows().get(slug)
    if row is None or row['state'] not in ('failed', 'running'):
        raise ValueError(f'{slug} does not have a failed or interrupted job.')
    ledger.record(slug, 'requeued', row['stage'], 0, artifact=row['artifact'])
    github.report('requeued', slug)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('scheduled', 'retry', 'status', 'requeue'), required=True)
    parser.add_argument('--topic')
    parser.add_argument('--execution-id', default=None)
    parser.add_argument('--state-dir', type=Path, default=Path('/home/node/.n8n/factory'))
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    if args.topic and (not valid_slug(args.topic) or args.mode == 'scheduled'):
        parser.error('--topic requires a slug and retry, status or requeue mode.')
    if args.mode == 'requeue' and not args.topic:
        parser.error('requeue requires --topic.')
    try:
        args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        database = args.state_dir / 'state.sqlite3'
        if args.mode == 'status':
            with closing(sqlite3.connect(database)) as db:
                github.report('status', args.topic, history=Ledger(db, args.execution_id).history(args.topic))
            return 0
        with run_lock(args.state_dir) as exclusive:
            if not exclusive:
                github.report('already_running', args.topic)
                return 0
            with closing(sqlite3.connect(database)) as db:
                ledger = Ledger(db, args.execution_id)
                if args.mode == 'requeue':
                    return requeue(ledger, args.topic)
                enabled = os.environ.get('FACTORY_ENABLE_GITHUB_PR') == '1'
                return job(args.root.resolve(), ledger, args.mode, args.topic, enabled)
    except (OSError, ValueError, KeyError, sqlite3.Error, github.PipelineError) as error:
        github.report('failed', args.topic, error=str(error)[:1500])
        return 1


if __name__ == '__main__':
    sys.exit(main())
