#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

APP = Path(os.environ.get(
    'LAIFUDREAMS_APP_ROOT',
    str(Path.home() / 'Library/Application Support/LaifuDreams')
)).expanduser().resolve()
PYTHON = APP / '.venv/bin/python'
DB = APP / 'data/laifudreams.db'
BACKUP = APP / 'scripts/backup_laifudreams.sh'
MIGRATE = APP / 'scripts/migrate_laifudreams.py'
LABEL = os.environ.get('LAIFUDREAMS_LAUNCH_LABEL', 'com.jordankinsley.laifudreams')
LOCAL = os.environ.get('LAIFUDREAMS_LOCAL_URL', 'http://127.0.0.1:5071').rstrip('/')
LOCK = APP / 'data/deployment.lock'
RECOVERY_ROOT = Path.home() / 'Library/Application Support/LaifuDreams-Deployments'


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, *, check=True, capture=True, env=None):
    cp = subprocess.run(
        [str(x) for x in cmd],
        text=True,
        capture_output=capture,
        env=env,
    )
    if check and cp.returncode != 0:
        detail = (cp.stdout or '') + (cp.stderr or '')
        raise RuntimeError(
            f"Command failed ({cp.returncode}): {' '.join(map(str, cmd))}\n{detail.strip()}"
        )
    return cp


def schema_version() -> int:
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=5)
    try:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if not exists:
            return 0
        row = con.execute('SELECT MAX(version) FROM schema_migrations').fetchone()
        return int(row[0] or 0)
    finally:
        con.close()


def integrity_ok(path: Path) -> bool:
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
    try:
        return con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    finally:
        con.close()


def safe_rel(value: str) -> Path:
    p = Path(value)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        raise ValueError(f'Unsafe relative path: {value!r}')
    return p


def safe_target(value: str) -> Path:
    rel = safe_rel(value)
    forbidden_top = {'data', '.venv', 'backups', 'recovery'}
    if rel.parts[0] in forbidden_top:
        raise ValueError(f'Deployment target is forbidden: {value!r}')
    target = (APP / rel).resolve()
    if APP not in target.parents:
        raise ValueError(f'Target escapes app root: {value!r}')
    return target


def safe_payload(release: Path, value: str) -> Path:
    rel = safe_rel(value)
    path = (release / rel).resolve()
    if release.resolve() not in path.parents:
        raise ValueError(f'Payload escapes release root: {value!r}')
    return path


def read_manifest(release: Path) -> dict:
    path = release / 'release.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('format') != 1:
        raise ValueError('Unsupported release manifest format.')
    rid = str(data.get('release_id', '')).strip()
    allowed = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-'
    if not rid or any(ch not in allowed for ch in rid):
        raise ValueError('release_id contains unsupported characters.')
    files = data.get('files')
    if not isinstance(files, list) or not files:
        raise ValueError('Release must contain at least one file.')
    schema = data.get('schema') or {}
    if schema.get('mode', 'none') not in ('none', 'migrate'):
        raise ValueError('schema.mode must be none or migrate.')
    return data


@contextmanager
def deployment_lock():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(fd, 'r+') as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f'Another deployment is already running ({LOCK}).')
        handle.seek(0)
        handle.truncate()
        handle.write(f'pid={os.getpid()}\nstarted_at={utcnow()}\n')
        handle.flush()
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def wait_health(timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(LOCAL + '/health', timeout=5) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def http_check(spec: dict):
    path = str(spec.get('path', '/'))
    expected = int(spec.get('status', 200))
    with urllib.request.urlopen(LOCAL + path, timeout=10) as r:
        body = r.read().decode('utf-8', errors='replace')
        if r.status != expected:
            raise RuntimeError(f'HTTP check {path}: got {r.status}, expected {expected}.')
        needle = spec.get('contains')
        if needle is not None and str(needle) not in body:
            raise RuntimeError(f'HTTP check {path}: required marker not found.')
        for name, value in (spec.get('headers') or {}).items():
            actual = r.headers.get(name)
            if actual is None or str(value).lower() not in actual.lower():
                raise RuntimeError(
                    f'HTTP check {path}: header {name!r} mismatch ({actual!r}).'
                )


def static_check(path: Path):
    suffix = path.suffix.lower()
    if suffix == '.py':
        run([PYTHON, '-m', 'py_compile', path])
    elif suffix in ('.html', '.jinja', '.jinja2'):
        code = (
            'from pathlib import Path; from jinja2 import Environment; '
            'Environment().parse(Path(__import__("sys").argv[1]).read_text(encoding="utf-8")); '
            'print("Jinja parse: PASSED")'
        )
        run([PYTHON, '-c', code, path])
    elif suffix == '.json':
        json.loads(path.read_text(encoding='utf-8'))


def backup(require_usb: bool):
    cmd = [BACKUP]
    if require_usb:
        cmd.append('--require-usb')
    cp = run(cmd)
    output = (cp.stdout or '') + (cp.stderr or '')
    print(output, end='' if output.endswith('\n') else '\n')
    local = None
    usb_verified = False
    for line in output.splitlines():
        if line.startswith('Local: '):
            local = Path(line[7:].strip())
        if line.strip() == 'USB: verified':
            usb_verified = True
    if local is None or not local.is_dir():
        raise RuntimeError('Could not resolve verified local C2 backup directory.')
    backup_db = local / 'laifudreams.db'
    if not backup_db.is_file() or not integrity_ok(backup_db):
        raise RuntimeError('C2 backup database failed independent integrity verification.')
    if require_usb and not usb_verified:
        raise RuntimeError('This release requires a verified USB backup.')
    return local, usb_verified


def launch_domain():
    return f'gui/{os.getuid()}/{LABEL}'


def stop_service():
    run(['launchctl', 'bootout', launch_domain()], check=False)
    deadline = time.time() + 15
    while time.time() < deadline:
        cp = run(['launchctl', 'print', launch_domain()], check=False)
        if cp.returncode != 0:
            return
        time.sleep(0.5)
    raise RuntimeError('LaifuDreams did not stop cleanly.')


def start_service():
    plist = Path.home() / 'Library/LaunchAgents/com.jordankinsley.laifudreams.plist'
    cp = run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', plist], check=False)
    if cp.returncode != 0:
        run(['launchctl', 'kickstart', '-k', launch_domain()])
    if not wait_health():
        raise RuntimeError('LaifuDreams health did not recover.')


def restart_service():
    run(['launchctl', 'kickstart', '-k', launch_domain()])
    if not wait_health():
        raise RuntimeError('LaifuDreams health did not recover after restart.')


def install_file(src: Path, target: Path, mode: int | None):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / ('.' + target.name + f'.deploy.{os.getpid()}')
    shutil.copy2(src, tmp)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, target)


def restore_db(backup_dir: Path):
    src = backup_dir / 'laifudreams.db'
    if not src.is_file() or not integrity_ok(src):
        raise RuntimeError('Rollback database backup is missing or invalid.')
    tmp = DB.parent / ('.laifudreams.db.rollback.' + str(os.getpid()))
    shutil.copy2(src, tmp)
    # A restored main DB must never inherit sidecars from the database it replaces.
    # This is required once R1.2 enables WAL mode. The service is stopped before
    # rollback reaches this function, so removing stale sidecars is safe.
    for suffix in ('-wal', '-shm'):
        sidecar = Path(str(DB) + suffix)
        try:
            sidecar.unlink()
        except FileNotFoundError:
            pass
    os.replace(tmp, DB)


def main():
    parser = argparse.ArgumentParser(description='LaifuDreams verified deployment wrapper')
    parser.add_argument('release_dir')
    args = parser.parse_args()

    release = Path(args.release_dir).expanduser().resolve()
    manifest = read_manifest(release)
    rid = manifest['release_id']
    schema = manifest.get('schema') or {}
    schema_mode = schema.get('mode', 'none')
    before_version = int(schema.get('before', schema.get('after', 0)))
    after_version = int(schema.get('after', before_version))
    require_usb = bool(manifest.get('require_usb_backup', False))
    restart = bool(manifest.get('restart', True))

    foundations = (APP.is_dir(), DB.is_file(), PYTHON.is_file(), BACKUP.is_file(), MIGRATE.is_file())
    if not all(foundations):
        raise RuntimeError('Required LaifuDreams deployment foundations are missing.')
    if not integrity_ok(DB):
        raise RuntimeError('Live database integrity_check failed before deployment.')

    file_entries = []
    for item in manifest['files']:
        target = safe_target(str(item['target']))
        payload = safe_payload(release, str(item['payload']))
        if not target.is_file():
            raise RuntimeError(f'Target does not exist: {target}')
        if not payload.is_file():
            raise RuntimeError(f'Payload does not exist: {payload}')
        expected = str(item.get('expected_current_sha256', '')).lower()
        payload_hash = str(item.get('payload_sha256', '')).lower()
        if expected and sha256(target) != expected:
            raise RuntimeError(f'Target drift detected before deployment: {item["target"]}')
        if payload_hash and sha256(payload) != payload_hash:
            raise RuntimeError(f'Payload checksum mismatch: {item["payload"]}')
        phase = item.get('phase', 'post_migration')
        if phase not in ('pre_migration', 'post_migration'):
            raise RuntimeError('File phase must be pre_migration or post_migration.')
        mode_value = item.get('mode')
        mode = int(str(mode_value), 8) if mode_value is not None else None
        file_entries.append((item, target, payload, phase, mode))

    current = schema_version()
    if current != before_version:
        raise RuntimeError(
            f'Schema preflight mismatch: current={current}, expected={before_version}.'
        )
    status = run([PYTHON, MIGRATE, 'status'], check=False)
    if schema_mode == 'none' and status.returncode != 0:
        raise RuntimeError(
            'Migration status is not current before no-schema release.\n'
            + (status.stdout or '') + (status.stderr or '')
        )

    print('=== RELEASE PREFLIGHT ===')
    print('Release:', rid)
    print('Schema mode:', schema_mode)
    print('Schema before/after:', before_version, after_version)
    print('Targets:', len(file_entries))

    for _, _, payload, _, _ in file_entries:
        static_check(payload)
    print('Static checks: PASSED')

    recovery = RECOVERY_ROOT / (
        datetime.now().strftime('%Y%m%d_%H%M%S') + '-' + rid
    )
    originals = recovery / 'originals'
    stage = recovery / 'stage'
    originals.mkdir(parents=True, exist_ok=False)
    stage.mkdir(parents=True, exist_ok=True)

    for item, target, payload, phase, mode in file_entries:
        rel = safe_rel(str(item['target']))
        orig = originals / rel
        orig.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, orig)
        staged = stage / rel
        staged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(payload, staged)
        static_check(staged)

    backup_dir, usb_verified = backup(require_usb)
    print('Verified backup:', backup_dir)

    db_migrated = False
    service_stopped = False
    rolled_back = False

    def rollback(reason):
        nonlocal rolled_back, service_stopped
        if rolled_back:
            return
        rolled_back = True
        print('ROLLBACK:', reason)
        try:
            if not service_stopped:
                stop_service()
                service_stopped = True
        except Exception as exc:
            print('Rollback stop warning:', exc, file=sys.stderr)
        for item, target, payload, phase, mode in reversed(file_entries):
            rel = safe_rel(str(item['target']))
            orig = originals / rel
            if orig.is_file():
                install_file(orig, target, None)
        if db_migrated:
            restore_db(backup_dir)
        try:
            start_service()
            service_stopped = False
            print('Rollback health: PASSED')
        except Exception as exc:
            print('Rollback restart warning:', exc, file=sys.stderr)

    try:
        with deployment_lock():
            pre = [x for x in file_entries if x[3] == 'pre_migration']
            post = [x for x in file_entries if x[3] == 'post_migration']

            if schema_mode == 'migrate' or pre:
                stop_service()
                service_stopped = True

            for item, target, payload, phase, mode in pre:
                install_file(stage / safe_rel(str(item['target'])), target, mode)

            if schema_mode == 'migrate':
                cp = run([PYTHON, MIGRATE, 'migrate'])
                print(cp.stdout, end='')
                db_migrated = True
                if schema_version() != after_version:
                    raise RuntimeError(
                        'Schema version after migration is not the manifest target.'
                    )
            elif before_version != after_version:
                raise RuntimeError('No-schema release cannot change schema version.')

            for item, target, payload, phase, mode in post:
                install_file(stage / safe_rel(str(item['target'])), target, mode)

            if service_stopped:
                start_service()
                service_stopped = False
            elif restart:
                restart_service()
            elif not wait_health():
                raise RuntimeError('Health failed after deployment.')

            if schema_version() != after_version:
                raise RuntimeError(
                    'Final schema version does not match release manifest.'
                )
            cp = run([PYTHON, MIGRATE, 'status'], check=False)
            if cp.returncode != 0:
                raise RuntimeError(
                    'Final migration status failed.\n'
                    + (cp.stdout or '') + (cp.stderr or '')
                )
            for check in manifest.get('http_checks') or []:
                http_check(check)

            manifest_out = {
                'format': 1,
                'release_id': rid,
                'deployed_at': utcnow(),
                'backup': str(backup_dir),
                'usb_verified': usb_verified,
                'schema_mode': schema_mode,
                'schema_before': before_version,
                'schema_after': after_version,
                'health': 'passed',
                'http_checks': 'passed',
                'rollback_required': False,
                'files': [],
                'source_release': str(release),
            }
            for item, target, payload, phase, mode in file_entries:
                rel = safe_rel(str(item['target']))
                manifest_out['files'].append({
                    'target': str(rel),
                    'before_sha256': sha256(originals / rel),
                    'after_sha256': sha256(target),
                    'payload_sha256': sha256(payload),
                    'phase': phase,
                })
            manifest_path = recovery / 'manifest.json'
            manifest_path.write_text(
                json.dumps(manifest_out, indent=2) + '\n', encoding='utf-8'
            )
            os.chmod(manifest_path, 0o600)

        print('=== DEPLOYMENT COMPLETE ===')
        print('Release:', rid)
        print('Health: PASSED')
        print('Schema version:', after_version)
        print('Recovery manifest:', recovery / 'manifest.json')
        return 0
    except Exception as exc:
        rollback(str(exc))
        raise


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f'DEPLOYMENT ERROR: {exc}', file=sys.stderr)
        raise SystemExit(1)
