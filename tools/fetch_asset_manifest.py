"""Audit or download missing paths from build_asset_manifest.py.

Dry run by default; --download enables network requests. Candidates require
--include-candidates. Existing files, including patched SWFs, are never replaced.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from build_asset_manifest import CDN, safe

OFFICIAL = "http://res135-bmclas-sq.7road.net/"
FALLBACKS = ("http://cdn-sqhw.7road.net/", "http://res114lortr.creaction-network.com:8080/")
# This CDN returns 403 for nonexistent objects as well as 404.
UNAVAILABLE = {"HTTP 403", "HTTP 404"}


def target_for(root, path):
    if not isinstance(path, str) or not safe(path):
        raise ValueError("Unsafe asset path")
    target = root / path
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("Asset path escapes CDN")
    return target


def remote_paths(path):
    # The Flash client normalizes resource URLs; preserve exact-case fallback
    # for mirrors that may store mixed-case names.
    return tuple(dict.fromkeys((path.lower(), path)))


def fetch(base, root, path, remote_path=None):
    target = target_for(root, path)
    if target.exists():
        return "present"
    url = base.rstrip("/") + "/" + urllib.parse.quote(remote_path or path, safe="/")
    tmp = None
    try:
        with urllib.request.urlopen(url, timeout=45) as response:
            head = response.read(4096)
            if not head or "text/html" in response.headers.get("Content-Type", "").lower() or head.lstrip().lower().startswith((b"<html", b"<!doctype html")):
                return "invalid response"
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
                tmp = Path(out.name)
                out.write(head)
                size = len(head)
                while chunk := response.read(65536):
                    out.write(chunk)
                    size += len(chunk)
                expected = response.headers.get("Content-Length")
                if expected is not None and size != int(expected):
                    return "truncated response"
            # Hard link publishes a complete file atomically without replacing an
            # existing destination (including on Windows NTFS).
            try:
                os.link(tmp, target)
            except FileExistsError:
                return "present"
        return "downloaded"
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}"
    except (OSError, ValueError) as exc:
        return f"error: {exc}"
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("asset_manifest.json"))
    parser.add_argument("--cdn", type=Path, default=CDN)
    parser.add_argument("--base", default=OFFICIAL)
    parser.add_argument("--fallback", action="append", default=[], help="Additional CDN URL; repeat to set an explicit fallback list")
    parser.add_argument("--no-fallback", action="store_true", help="Use only --base")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--include-candidates", action="store_true")
    parser.add_argument("--prefix", default="")
    parser.add_argument("--delay", type=float, default=0.5)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--report", type=Path, default=Path("asset_fetch_report.jsonl"))
    parser.add_argument("--retry-unavailable", "--retry-404", dest="retry_unavailable", action="store_true", help="Retry cached HTTP 403 and 404 responses")
    args = parser.parse_args()
    if args.delay < 0 or (args.limit is not None and args.limit < 1):
        parser.error("Invalid delay or limit")
    if not args.cdn.is_dir():
        parser.error("CDN directory does not exist")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if manifest.get("schema") != 1:
        parser.error("Unsupported manifest schema")
    bases = list(dict.fromkeys(b.rstrip("/") + "/" for b in [args.base, *([] if args.no_fallback else (args.fallback or FALLBACKS))]))
    if any(urllib.parse.urlsplit(b).scheme not in ("http", "https") or not urllib.parse.urlsplit(b).hostname for b in bases):
        parser.error("CDN bases must be HTTP or HTTPS URLs")
    print("CDN priority: " + ", ".join(bases))
    previous_unavailable = set()
    if args.report.exists() and not args.retry_unavailable:
        for line in args.report.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                if row.get("base") and row.get("status") in UNAVAILABLE:
                    previous_unavailable.add((row["base"].rstrip("/") + "/", row.get("remote_path", row["path"])))
            except (ValueError, KeyError):
                continue
    pending = []
    for entry in manifest["assets"]:
        path = entry["path"]
        if not path.startswith(args.prefix) or (entry["candidate"] and not args.include_candidates):
            continue
        if not target_for(args.cdn, path).exists() and any((b, remote) not in previous_unavailable for b in bases for remote in remote_paths(path)):
            pending.append(path)
    pending = sorted(set(pending))
    print(f"Missing eligible paths: {len(pending)}; cached 403/404s: {len(previous_unavailable)}")
    if args.limit:
        pending = pending[:args.limit]
    if not args.download:
        for path in pending:
            print(path)
        print("Dry run: no network requests. Use --download to fetch.")
        return
    counts = Counter()
    errors = Counter()
    disabled = set()
    outcomes = Counter()
    with args.report.open("a", encoding="utf-8") as report:
        for path in pending:
            if len(disabled) == len(bases):
                print("All CDNs temporarily unavailable; stopping.")
                break
            success = False
            for base in bases:
                if base in disabled:
                    continue
                for remote in remote_paths(path):
                    if (base, remote) in previous_unavailable:
                        continue
                    status = fetch(base, args.cdn, path, remote)
                    counts[status] += 1
                    print(f"{status}: {path} [{base}{remote}]", flush=True)
                    report.write(json.dumps({"base": base, "path": path, "remote_path": remote, "status": status}) + "\n")
                    report.flush()
                    if status in UNAVAILABLE:
                        previous_unavailable.add((base, remote))
                    errors[base] = errors[base] + 1 if status.startswith("error:") else 0
                    if status in ("HTTP 429", "HTTP 503") or errors[base] >= 5:
                        disabled.add(base)
                        print(f"Pausing CDN for this run: {base}", flush=True)
                    time.sleep(args.delay)
                    if status in ("downloaded", "present"):
                        success = True
                        break
                    if base in disabled:
                        break
                if success:
                    break
            if success:
                outcomes["resolved"] += 1
            elif all((b, remote) in previous_unavailable for b in bases for remote in remote_paths(path)):
                outcomes["unavailable on all CDNs"] += 1
            else:
                outcomes["unresolved; retry later"] += 1
    print("Requests:", dict(counts))
    print("Assets:", dict(outcomes))


if __name__ == "__main__":
    main()
