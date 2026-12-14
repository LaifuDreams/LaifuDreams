#!/usr/bin/env python3
"""Read-only LaifuDreams storage checks and explicitly selected backup verification."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

GIB = 1024 ** 3
LABEL = 'com.jordankinsley.laifudreams.storage-watch'
ROOT = Path.home() / 'Library/Application Support/LaifuDreams'
BACKUP = Path('/Volumes/BACKUP')


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def mounted(path):
    return path.is_dir() and os.path.ismount(path)


def capacity(path, warning, critical):
    try:
        usage = shutil.disk_usage(path)
    except OSError as error:
        return {'status': 'unknown', 'error': str(error)}
    state = 'critical' if usage.free < critical * GIB else 'warning' if usage.free < warning * GIB else 'ok'
    return {'status': state, 'free_bytes': usage.free, 'free_gib': round(usage.free / GIB, 2),
            'total_bytes': usage.total}


def notify(message):
    if sys.platform == 'darwin':
        result = subprocess.run(['/usr/bin/osascript', '-e',
            'on run argv\ndisplay notification (item 1 of argv) with title "LaifuDreams storage"\nend run',
            message], capture_output=True, timeout=10)
        if result.returncode:
            print('LaifuDreams notification failed; check status.json.', file=sys.stderr)


def monitor(args):
    app = args.root.resolve(strict=True)
    ops = app / 'ops'
    if not (app / 'app.py').is_file() or ops.is_symlink() or not ops.is_dir():
        raise ValueError('Expected the installed LaifuDreams application and ops directory')
    current = {'time_utc':timestamp(), 'application':capacity(app,args.warning_gib,args.critical_gib),
               'backup_volume':capacity(args.volume,args.warning_gib,args.critical_gib)
               if mounted(args.volume) else {'status':'unmounted'}}
    state = ops / 'storage-status.json'
    if state.is_symlink():
        raise ValueError('Status path is a symlink')
    try:
        old = json.loads(state.read_text())
    except (FileNotFoundError, ValueError):
        old = {}
    states = ('application', 'backup_volume')
    changes = [f'{key.replace("_"," ")} {current[key]["status"]}'
               for key in states if current[key]['status'] != old.get(key, {}).get('status')]
    unhealthy = any(current[key]['status'] != 'ok' for key in states)
    last_notice = old.get('last_notice_utc')
    elapsed = float('inf')
    if last_notice:
        try:
            elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(last_notice)).total_seconds()
        except (ValueError, TypeError):
            pass
    alert = unhealthy and (changes or elapsed >= 24 * 3600)
    current['last_notice_utc'] = current['time_utc'] if alert else last_notice
    print(json.dumps(current, indent=2), flush=True)
    if not args.read_only:
        if alert:
            notify(', '.join(changes) if changes else 'A storage warning is still active.')
        with tempfile.NamedTemporaryFile(dir=ops, prefix='.ld-watch-', mode='w', delete=False) as file:
            staged = Path(file.name)
            try:
                json.dump(current, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
                os.replace(staged, state)
            finally:
                staged.unlink(missing_ok=True)
    return 2 if unhealthy else 0


def verify(args):
    item = args.file.expanduser().resolve(strict=True)
    if not item.is_file():
        raise ValueError('Select an existing backup file')
    if args.sqlite and not args.expected_sha256:
        raise ValueError('Provide the trusted SHA-256 for an offline SQLite copy')
    if args.sqlite and (not mounted(args.volume) or not item.is_relative_to(args.volume.resolve())):
        raise ValueError('SQLite checks require an offline backup on the selected mounted volume')
    with item.open('rb') as stream:
        before = os.fstat(stream.fileno())
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if args.expected_sha256 and not hmac.compare_digest(digest, args.expected_sha256.lower()):
            raise ValueError('SHA-256 mismatch')
        stream.seek(0)
        if zipfile.is_zipfile(stream):
            with zipfile.ZipFile(stream) as archive:
                if not archive.infolist():
                    raise ValueError('Empty archive')
                if (bad := archive.testzip()) is not None:
                    raise ValueError(f'ZIP CRC mismatch: {bad}')
                print(f'ZIP CRC verified for {len(archive.infolist())} entries')
        elif args.sqlite:
            if any(Path(str(item)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
                raise ValueError('Select a self-contained SQLite copy without active sidecars')
            with sqlite3.connect(item.as_uri()+'?mode=ro&immutable=1', uri=True) as database:
                database.execute('PRAGMA query_only=ON')
                if database.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise ValueError('SQLite integrity_check failed')
            print('SQLite integrity_check passed')
        elif not args.expected_sha256:
            raise ValueError('Provide a trusted SHA-256 for this non-ZIP artifact')
        after = item.stat()
        if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns) != (
            after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
            raise ValueError('Backup changed during verification')
    print(f'SHA-256 {digest}  {item.name}')
    return 0


def review_backups(args):
    directory = args.directory.expanduser().resolve(strict=True)
    if not mounted(args.volume) or not directory.is_relative_to(args.volume.resolve()):
        raise ValueError('Select the LaifuDreams backup directory on the mounted backup volume')
    now = datetime.now(timezone.utc)
    points = []
    temporary = []
    for item in directory.iterdir():
        if item.is_symlink() or not item.is_file():
            continue
        modified = datetime.fromtimestamp(item.stat().st_mtime, timezone.utc)
        if item.suffix.lower() in {'.part', '.partial', '.tmp'}:
            if now - modified >= timedelta(days=2):
                temporary.append(item.name)
        elif item.suffix.lower() in {'.zip', '.db', '.sqlite', '.sqlite3'}:
            points.append((modified, item.name))
    points.sort(reverse=True)
    daily, weekly, monthly = set(), set(), set()
    keep, review = [], []
    for index, (modified, name) in enumerate(points):
        age = now - modified
        day = modified.date()
        year, week, _ = modified.isocalendar()
        month = (modified.year, modified.month)
        retain = (index < 3 or (age < timedelta(days=14) and day not in daily)
                  or (age < timedelta(weeks=8) and (year, week) not in weekly)
                  or (age < timedelta(days=366) and month not in monthly))
        (keep if retain else review).append(name)
        daily.add(day)
        weekly.add((year, week))
        monthly.add(month)
    print(json.dumps({'directory':str(directory), 'keep_candidates':keep,
                      'retention_review':review, 'temporary_review':sorted(temporary)}, indent=2))
    return 0


def launch_agent(args):
    root = args.root.resolve(strict=True)
    program = root / 'ops/ld_storage_watch.py'
    python = args.python.expanduser().absolute()
    if not program.is_file() or not python.is_file() or not os.access(python, os.X_OK):
        raise ValueError('Install the monitor and provide the application Python executable')
    path = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
    agent = {'Label': LABEL, 'ProgramArguments':[str(python),str(program),'--root',str(root),'monitor'],
             'RunAtLoad':True, 'StartInterval':900,
             'StandardOutPath':'/dev/null', 'StandardErrorPath':'/dev/null'}
    encoded = plistlib.dumps(agent)
    if args.install:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open('xb') as file:
                file.write(encoded)
                file.flush()
                os.fsync(file.fileno())
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != encoded:
                raise ValueError(f'Existing agent differs: {path}')
        print(path)
    else:
        sys.stdout.buffer.write(encoded)
    return 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--volume', type=Path, default=BACKUP)
    sub=parser.add_subparsers(dest='action',required=True)
    check=sub.add_parser('monitor')
    check.add_argument('--read-only',action='store_true')
    check.add_argument('--warning-gib',type=int,default=15)
    check.add_argument('--critical-gib',type=int,default=5)
    archive=sub.add_parser('verify-backup')
    archive.add_argument('file',type=Path)
    archive.add_argument('--expected-sha256')
    archive.add_argument('--sqlite',action='store_true')
    review=sub.add_parser('review-backups')
    review.add_argument('directory',type=Path)
    agent=sub.add_parser('launch-agent')
    agent.add_argument('--python',type=Path,required=True)
    agent.add_argument('--install',action='store_true')
    args=parser.parse_args()
    try:
        if args.action=='monitor':
            if not args.warning_gib > args.critical_gib > 0:
                raise ValueError('Warning must be higher than critical, and both must be positive')
            return monitor(args)
        if args.action=='verify-backup':
            if args.expected_sha256 and not re.fullmatch(r'[0-9a-fA-F]{64}',args.expected_sha256):
                raise ValueError('Expected SHA-256 must have 64 hexadecimal characters')
            return verify(args)
        if args.action=='review-backups':
            return review_backups(args)
        return launch_agent(args)
    except (ValueError,OSError,sqlite3.Error,zipfile.BadZipFile,subprocess.SubprocessError) as error:
        parser.exit(1,f'FAIL: {error}\n')


if __name__=='__main__':
    sys.exit(main())
