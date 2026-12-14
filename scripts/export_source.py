#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

SENSITIVE_NAME_RX = re.compile(
    r"(secret|password|passwd|credential|token|oauth|turnstile|api[_-]?key|"
    r"analytics[_-]?hmac|email[_-]?ingest|initial[_-]?admin|private[_-]?key|"
    r"\.pem$|\.p12$|\.pfx$|id_rsa|id_ed25519)",
    re.I,
)
HISTORICAL_RX = re.compile(
    r"(\.pre[-_.]|\.backup[-_.]|\.before[-_.]|\.bak$|\.old$|\.orig$|~$)",
    re.I,
)
TEXT_EXTENSIONS = {
    ".py", ".html", ".css", ".js", ".txt", ".md", ".json",
    ".toml", ".yaml", ".yml", ".sh", ".gitignore", ".exportignore",
}
FORBIDDEN_SUFFIXES = {
    ".db", ".sqlite", ".sqlite3", ".log", ".out", ".err",
    ".pyc", ".pem", ".p12", ".pfx", ".key",
}
MAX_FINGERPRINT_SOURCE = 128 * 1024

def die(msg: str) -> None:
    raise SystemExit(f"EXPORT REFUSED: {msg}")

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()

def load_policy(path: Path) -> dict:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if obj.get("format") != 1:
        die("unsupported policy format")
    return obj

def is_under_forbidden_root(rel: str, policy: dict) -> bool:
    p = PurePosixPath(rel)
    for root in policy.get("forbidden_roots", []):
        rp = PurePosixPath(root)
        if p == rp or rp in p.parents:
            return True
    return False

def validate_candidate(rel: str, path: Path, policy: dict) -> None:
    p = PurePosixPath(rel)
    if path.is_symlink():
        die(f"symlink is not exportable: {rel}")
    if is_under_forbidden_root(rel, policy):
        die(f"allowlist produced forbidden-root path: {rel}")
    if any(part in {"__pycache__", ".git"} for part in p.parts):
        die(f"cache/VCS path is not exportable: {rel}")
    if path.suffix.lower() in FORBIDDEN_SUFFIXES:
        die(f"forbidden file type: {rel}")
    if SENSITIVE_NAME_RX.search(path.name):
        die(f"sensitive-looking filename reached allowlist: {rel}")
    if HISTORICAL_RX.search(path.name):
        die(f"historical/checkpoint-looking filename reached allowlist: {rel}")

def collect_allowed(root: Path, policy: dict) -> list[tuple[str, Path]]:
    items: dict[str, Path] = {}
    for rel in policy.get("root_files", []) + policy.get("extra_root_files", []):
        p = root / rel
        if p.is_file():
            validate_candidate(rel, p, policy)
            items[rel] = p

    for tree in policy.get("trees", []):
        base = root / tree["path"]
        if not base.is_dir():
            continue
        extensions = {x.lower() for x in tree["extensions"]}
        for p in base.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() not in extensions:
                continue
            rel = rel_posix(p, root)
            # Skip historical files discovered during recursive selection.
            if HISTORICAL_RX.search(p.name):
                continue
            validate_candidate(rel, p, policy)
            items[rel] = p

    missing = [x for x in policy.get("required_files", []) if x not in items]
    if missing:
        die("required source file(s) missing from allowlist: " + ", ".join(missing))
    return sorted(items.items())

def textish(path: Path) -> bool:
    if path.name in {".gitignore", ".exportignore"}:
        return True
    return path.suffix.lower() in TEXT_EXTENSIONS

def sensitive_sources(root: Path) -> list[Path]:
    candidates = []
    scan_roots = [root / "data", root / "recovery", root]
    seen = set()
    for base in scan_roots:
        if not base.exists():
            continue
        iterator = base.iterdir() if base == root else base.rglob("*")
        for p in iterator:
            try:
                if not p.is_file() or p.is_symlink():
                    continue
            except OSError:
                continue
            if p in seen:
                continue
            seen.add(p)
            if SENSITIVE_NAME_RX.search(p.name):
                try:
                    if p.stat().st_size <= MAX_FINGERPRINT_SOURCE:
                        candidates.append(p)
                except OSError:
                    pass
    return candidates

def extract_secret_fingerprints(root: Path) -> set[bytes]:
    values: set[bytes] = set()
    for p in sensitive_sources(root):
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        if not raw or b"\x00" in raw:
            continue

        def add(v: bytes) -> None:
            v = v.strip()
            if len(v) >= 12:
                values.add(v)

        add(raw)
        for line in raw.splitlines():
            add(line)
        if p.suffix.lower() == ".json":
            try:
                obj = json.loads(raw.decode("utf-8"))
            except Exception:
                obj = None
            def walk(x):
                if isinstance(x, dict):
                    for v in x.values():
                        walk(v)
                elif isinstance(x, list):
                    for v in x:
                        walk(v)
                elif isinstance(x, str):
                    add(x.encode("utf-8"))
            walk(obj)
    return values

def scan_for_secret_values(files: list[tuple[str, Path]], fingerprints: set[bytes]) -> None:
    if not fingerprints:
        return
    for rel, path in files:
        if not textish(path):
            continue
        data = path.read_bytes()
        for secret in fingerprints:
            if secret and secret in data:
                die(f"known secret value fingerprint found in source file: {rel}")

def extract_env_keys(files: list[tuple[str, Path]]) -> list[str]:
    keys = set()
    for rel, path in files:
        if path.suffix.lower() != ".py":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                base = node.func.value
                if attr in {"getenv", "get"} and node.args:
                    if isinstance(base, ast.Name) and base.id == "os" and attr == "getenv":
                        arg = node.args[0]
                    elif (
                        isinstance(base, ast.Attribute)
                        and isinstance(base.value, ast.Name)
                        and base.value.id == "os"
                        and base.attr == "environ"
                        and attr == "get"
                    ):
                        arg = node.args[0]
                    else:
                        arg = None
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        keys.add(arg.value)
            if isinstance(node, ast.Subscript):
                base = node.value
                if (
                    isinstance(base, ast.Attribute)
                    and isinstance(base.value, ast.Name)
                    and base.value.id == "os"
                    and base.attr == "environ"
                ):
                    sl = node.slice
                    if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                        keys.add(sl.value)
    return sorted(keys)

def current_sensitive_names(root: Path) -> list[str]:
    out = []
    data = root / "data"
    if data.is_dir():
        for p in sorted(data.iterdir()):
            if p.is_file() and SENSITIVE_NAME_RX.search(p.name):
                out.append(f"data/{p.name}")
    return out

def schema_metadata(db_path: Path) -> tuple[str, str]:
    if not db_path.is_file():
        return "-- database unavailable\n", "schema_migrations table unavailable\n"
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = con.execute(
            """
            SELECT type, name, sql
            FROM sqlite_schema
            WHERE sql IS NOT NULL
              AND name NOT LIKE 'sqlite_%'
            ORDER BY CASE type WHEN 'table' THEN 1 WHEN 'index' THEN 2
                               WHEN 'view' THEN 3 WHEN 'trigger' THEN 4 ELSE 5 END,
                     name
            """
        ).fetchall()
        ddl = ["-- Schema-only export. No table rows are included.", ""]
        for typ, name, sql in rows:
            ddl.append(f"-- {typ}: {name}")
            ddl.append(sql.rstrip(";") + ";")
            ddl.append("")

        mig = ["Schema migration history (version/name only; no timestamps/data):"]
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if "schema_migrations" in tables:
            cols = [r[1] for r in con.execute("PRAGMA table_info(schema_migrations)")]
            if "version" in cols and "name" in cols:
                for ver, name in con.execute("SELECT version, name FROM schema_migrations ORDER BY version"):
                    mig.append(f"v{ver}: {name}")
            else:
                mig.append("schema_migrations exists but version/name columns were not recognized.")
        else:
            mig.append("schema_migrations table absent.")
        return "\n".join(ddl).rstrip() + "\n", "\n".join(mig) + "\n"
    finally:
        con.close()

def inspect_zip(zip_path: Path, policy: dict, fingerprints: set[bytes], required: list[str]) -> None:
    app_name = policy["application"]
    prefix = app_name + "-source-export/"
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        if not names:
            die("generated ZIP is empty")
        for name in names:
            if not name.startswith(prefix):
                die(f"unexpected ZIP root: {name}")
            rel = name[len(prefix):]
            pp = PurePosixPath(rel)
            if ".." in pp.parts or pp.is_absolute():
                die(f"unsafe ZIP member path: {name}")
            if is_under_forbidden_root(rel, policy):
                die(f"forbidden root included in ZIP: {rel}")
            if any(part in {"__pycache__", ".venv", "recovery", "backups", "logs"} for part in pp.parts):
                die(f"forbidden path included in ZIP: {rel}")
            if Path(rel).suffix.lower() in FORBIDDEN_SUFFIXES:
                die(f"forbidden file type included in ZIP: {rel}")
            if SENSITIVE_NAME_RX.search(Path(rel).name):
                die(f"sensitive-looking filename included in ZIP: {rel}")
            data = z.read(name)
            for secret in fingerprints:
                if secret and secret in data:
                    die(f"known secret value fingerprint found in ZIP member: {rel}")

        rel_names = {n[len(prefix):] for n in names}
        for rel in required:
            if rel not in rel_names:
                die(f"required exported file missing: {rel}")
        for meta in (
            "export-meta/schema.sql",
            "export-meta/migration-history.txt",
            "export-meta/config-keys.txt",
            "export-meta/source-files.txt",
            "EXPORT_NOTES.txt",
            "EXPORT_MANIFEST.json",
        ):
            if meta not in rel_names:
                die(f"required generated metadata missing: {meta}")

def main() -> None:
    ap = argparse.ArgumentParser(description="Create a fail-closed source-only audit/export ZIP.")
    ap.add_argument("--app-root", default=None)
    ap.add_argument("--policy", default=None)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    script = Path(__file__).resolve()
    root = Path(args.app_root).expanduser().resolve() if args.app_root else script.parent.parent.resolve()
    policy_path = Path(args.policy).expanduser().resolve() if args.policy else root / "source-export-policy.json"
    output = Path(args.output).expanduser().resolve()
    if root not in output.parents and output != root:
        pass
    if output.exists():
        die(f"output already exists: {output}")

    policy = load_policy(policy_path)
    files = collect_allowed(root, policy)
    fingerprints = extract_secret_fingerprints(root)
    scan_for_secret_values(files, fingerprints)

    db_path = root / policy["database"]
    schema_sql, migration_txt = schema_metadata(db_path)
    env_keys = extract_env_keys(files)
    sensitive_names = current_sensitive_names(root)

    config_lines = [
        "Configuration names only. Values are intentionally excluded.",
        "",
        "[environment variable keys referenced by exported Python]",
        *([f"- {x}" for x in env_keys] or ["- none detected"]),
        "",
        "[credential/config filenames present in live data/; names only]",
        *([f"- {x}" for x in sensitive_names] or ["- none detected"]),
        "",
    ]
    config_txt = "\n".join(config_lines)

    source_list = "\n".join(rel for rel, _ in files) + "\n"
    notes = f"""Safe source export for {policy['application']}

This archive was created from an explicit allowlist.
It intentionally excludes:
- live SQLite databases and all table rows
- credential/secret values
- logs, caches, virtual environments
- recovery trees, historical backups, checkpoints
- product/artwork media, thumbnails, originals, uploads
- plaintext bootstrap/password files

Generated export-meta/schema.sql contains schema DDL only.
Generated export-meta/migration-history.txt contains migration version/name only.
Generated export-meta/config-keys.txt contains configuration names only, never values.
"""

    output.parent.mkdir(parents=True, exist_ok=True)
    prefix = policy["application"] + "-source-export"
    checksums = {}
    manifest = {
        "format": 1,
        "application": policy["application"],
        "source_file_count": len(files),
        "generated_metadata": [
            "export-meta/schema.sql",
            "export-meta/migration-history.txt",
            "export-meta/config-keys.txt",
            "export-meta/source-files.txt",
            "EXPORT_NOTES.txt",
        ],
        "excluded_classes": [
            "secrets", "databases", "logs", "virtualenvs", "caches",
            "recovery", "backups", "media", "thumbnails", "originals",
        ],
        "secret_fingerprint_sources_detected": len(sensitive_sources(root)),
        "secret_values_exported": False,
        "database_rows_exported": False,
    }

    with tempfile.NamedTemporaryFile(prefix=".source-export-", suffix=".zip", delete=False, dir=str(output.parent)) as tf:
        tmp = Path(tf.name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for rel, path in files:
                data = path.read_bytes()
                arc = f"{prefix}/{rel}"
                z.writestr(arc, data)
                checksums[rel] = sha256_bytes(data)

            generated = {
                "export-meta/schema.sql": schema_sql.encode(),
                "export-meta/migration-history.txt": migration_txt.encode(),
                "export-meta/config-keys.txt": config_txt.encode(),
                "export-meta/source-files.txt": source_list.encode(),
                "EXPORT_NOTES.txt": notes.encode(),
            }
            for rel, data in generated.items():
                z.writestr(f"{prefix}/{rel}", data)
                checksums[rel] = sha256_bytes(data)

            checksum_txt = "\n".join(f"{checksums[k]}  {k}" for k in sorted(checksums)) + "\n"
            z.writestr(f"{prefix}/export-meta/checksums.sha256", checksum_txt.encode())
            manifest["checksummed_files"] = len(checksums)
            z.writestr(
                f"{prefix}/EXPORT_MANIFEST.json",
                (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(),
            )

        inspect_zip(
            tmp, policy, fingerprints,
            policy.get("required_files", []),
        )
        os.replace(tmp, output)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)

    with zipfile.ZipFile(output) as z:
        count = len([n for n in z.namelist() if not n.endswith("/")])
    print("SAFE SOURCE EXPORT PASSED")
    print("Application:", policy["application"])
    print("Source files:", len(files))
    print("ZIP members:", count)
    print("Secret values exported: NO")
    print("Database rows exported: NO")
    print("Output:", output)

if __name__ == "__main__":
    main()
