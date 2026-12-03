"""Audit/repair case-sensitive Flash avatar namespaces in a Wartune CDN.

Python 3.10+, standard library only. Audit is the default; --apply writes
validated repairs and retains a separate original backup. No folder renames.
"""
from __future__ import annotations

import argparse
import collections
import os
from pathlib import Path
import re
import struct
import tempfile
import zlib


class Unsupported(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Unsupported(message)


def split_resource(data):
    """Parse the header using DomainResourceLoad.loadFromBytes's field types."""
    p = 0
    while p < len(data):
        kind = data[p]
        p += 1
        if kind == 0:
            # The Flash switch has no default: zero consumes only its field byte.
            continue
        elif kind in (1, 4, 6):
            p += 1
        elif kind in (5, 7, 9):
            p += 4
        elif kind in (2, 3, 8):
            require(p + 2 <= len(data), 'truncated UTF length')
            p += 2 + int.from_bytes(data[p:p+2], 'big')
        elif kind == 16:
            require(p + 4 <= len(data), 'truncated SWF length')
            n = int.from_bytes(data[p:p+4], 'big')
            require(p + 4 + n == len(data), 'invalid embedded SWF length')
            return data[:p], data[p+4:]
        else:
            raise Unsupported(f'unknown header field {kind}')
    raise Unsupported('no embedded SWF')


def unpack_swf(swf):
    require(len(swf) >= 8, 'short SWF')
    if swf[:3] == b'CWS':
        decoder = zlib.decompressobj()
        body = decoder.decompress(swf[8:]) + decoder.flush()
        require(decoder.eof and not decoder.unused_data, 'invalid compressed stream')
    elif swf[:3] == b'FWS':
        body = swf[8:]
    else:
        raise Unsupported('unsupported SWF compression')
    require(len(body) + 8 == int.from_bytes(swf[4:8], 'little'), 'SWF length mismatch')
    return body


def tags(body):
    require(bool(body), 'empty SWF')
    p = (5 + 4 * (body[0] >> 3) + 7) // 8 + 4
    while p + 2 <= len(body):
        h = int.from_bytes(body[p:p+2], 'little')
        p += 2
        code, n = h >> 6, h & 63
        if n == 63:
            require(p + 4 <= len(body), 'short long tag')
            n = int.from_bytes(body[p:p+4], 'little')
            p += 4
        require(p + n <= len(body), 'truncated tag')
        yield code, p, p+n
        p += n
        if code == 0:
            return
    raise Unsupported('missing SWF End tag')


def abc_strings(data, p, end):
    """Yield byte ranges of ABC constant-pool UTF-8 strings only."""
    def varint():
        nonlocal p
        v = 0
        for i in range(5):
            require(p < end, 'truncated ABC integer')
            b = data[p]; p += 1
            v |= (b & 127) << (7*i)
            if not b & 128:
                return v
        raise Unsupported('invalid ABC integer')
    require(p + 4 <= end, 'short ABC header')
    minor, major = struct.unpack_from('<HH', data, p)
    require(major == 46 and minor == 16, f'unsupported ABC version {major}.{minor}')
    p += 4
    for _ in range(2):
        for __ in range(max(0, varint()-1)):
            varint()
    double_count = varint()
    p += 8 * max(0, double_count-1)
    require(p <= end, 'truncated ABC doubles')
    for _ in range(max(0, varint()-1)):
        n = varint()
        require(p+n <= end, 'truncated ABC string')
        yield p, p+n
        p += n


def inspect(data, expected):
    header, swf = split_resource(data)
    body = unpack_swf(swf)
    updated = bytearray(body)
    exports = []
    changes = 0
    # Match only a complete package name or a qualified name, never bitmap bytes.
    pattern = re.compile(rb'^' + re.escape(expected) + rb'(?=[.:]|$)', re.I | re.ASCII)
    metadata_pattern = re.compile(rb'^v' + re.escape(expected.removeprefix(b'asset.')) + rb'(?=_(?:spara|wpara)$)', re.I | re.ASCII)
    def edit(start, end):
        nonlocal changes
        old = body[start:end]
        new = pattern.sub(expected, old)
        new = metadata_pattern.sub(b'v' + expected.removeprefix(b'asset.'), new)
        if old != new:
            updated[start:end] = new
            changes += 1
        return new
    for code, start, end in tags(body):
        if code in (56, 76):  # ExportAssets, SymbolClass
            require(start+2 <= end, 'short symbol table')
            count = int.from_bytes(body[start:start+2], 'little')
            p = start+2
            for _ in range(count):
                require(p+2 <= end, 'short symbol ID')
                p += 2
                q = body.find(b'\0', p, end)
                require(q >= 0, 'unterminated symbol')
                exports.append(edit(p,q))
                p = q+1
            require(p == end, 'unexpected symbol table tail')
        elif code in (72, 82):  # DoABC / DoABCDefine
            p = start
            if code == 82:
                q = body.find(b'\0', start+4, end)
                require(q >= 0, 'unterminated ABC name')
                p = q+1
            for a,b in abc_strings(body,p,end):
                edit(a,b)
    require(expected + b'.S_0_0' in exports, 'expected S_0_0 export not found; no change')
    if not changes:
        return data, 0
    newbody = bytes(updated)
    # Same-length substitutions preserve all SWF tag offsets and ABC lengths.
    require(len(newbody) == len(body), 'unexpected length change')
    newswf = swf[:8] + (zlib.compress(newbody, 9) if swf[:3] == b'CWS' else newbody)
    result = header + len(newswf).to_bytes(4,'big') + newswf
    require(unpack_swf(split_resource(result)[1]) == newbody, 'round-trip verification failed')
    return result, changes


def expected_namespace(path):
    name = f'asset.{path.parent.name}_{path.stem}'.lower()
    require(name.isascii(), 'non-ASCII resource name')
    return name.encode('ascii')


def repair(data, expected):
    result, changes = inspect(data, expected)
    if changes:
        require(inspect(result, expected) == (result, 0), 'repair is not idempotent')
    return result, changes


def atomic_write(path, data):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.avatar-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cdn', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--audit', action='store_true', help='report only (default)')
    mode.add_argument('--apply', action='store_true', help='write verified repairs')
    parser.add_argument('--quiet-skips', action='store_true', help='summarize skipped files instead of printing every path')
    parser.add_argument('--backup-dir', type=Path, help='default: sibling avatar-case-backups directory')
    args = parser.parse_args()
    cdn = args.cdn.resolve()
    avatar = cdn / 'swf' / 'avatar'
    if not avatar.is_dir():
        parser.error(f'avatar directory not found: {avatar}')
    backup = (args.backup_dir or cdn.parent / 'avatar-case-backups').resolve()
    if backup == cdn or cdn in backup.parents:
        parser.error('backup directory must be outside the CDN')
    counts = collections.Counter()
    reasons = collections.Counter()
    for path in sorted(avatar.rglob('*.bswf')):
        rel = path.relative_to(cdn)
        try:
            require(not path.is_symlink() and path.resolve().is_relative_to(avatar.resolve()), 'symlink or external path')
            original = path.read_bytes()
            fixed, changes = repair(original, expected_namespace(path))
            if not changes:
                counts['valid'] += 1
                continue
            if args.apply:
                dest = backup / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    require(dest.read_bytes() == original, 'existing backup differs; refusing overwrite')
                else:
                    with dest.open('xb') as f:
                        f.write(original)
                        f.flush()
                        os.fsync(f.fileno())
                require(path.read_bytes() == original, 'source changed during scan')
                atomic_write(path, fixed)
            status = 'repaired' if args.apply else 'repairable'
            counts[status] += 1
            print(f'{status}: {rel} ({changes} references)')
        except (Unsupported, OSError, zlib.error, struct.error) as exc:
            counts['skipped'] += 1
            reasons[str(exc)] += 1
            if not args.quiet_skips:
                print(f'skipped: {rel}: {exc}')
    print('Summary:', ', '.join(f'{k}={counts[k]}' for k in ('valid','repairable','repaired','skipped')))
    for reason, count in reasons.most_common():
        print(f'  skipped {count}: {reason}')
    return int(bool(counts['skipped']))


if __name__ == '__main__':
    raise SystemExit(main())
