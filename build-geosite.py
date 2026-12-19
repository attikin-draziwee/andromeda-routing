#!/usr/bin/env python3
"""Append an independent Xray GeoSite category to an intact upstream database."""
import argparse
import hashlib
import pathlib
import re
import sys

CODE = "ANDROMEDA-RU-EXTRA"
REQUIRED = {"CATEGORY-RU", "TLD-RU", "CATEGORY-ADS-ALL"}
MAX_BASE = 64 * 1024 * 1024
MAX_LIST = 65536
KEYWORD_PREFIX = "keyword:"
KEYWORD_MIN = 4
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")

def read_limited(path, limit):
    with open(path, "rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name}: size limit exceeded")
    return data

def varint(number):
    if number < 0:
        raise ValueError("negative varint")
    result = bytearray()
    while number >= 128:
        result.append((number & 127) | 128)
        number >>= 7
    result.append(number)
    return bytes(result)

def read_varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise ValueError("truncated varint")
        b = data[pos]
        pos += 1
        if shift == 63 and b > 1:
            raise ValueError("varint overflow")
        value |= (b & 127) << shift
        if b < 128:
            return value, pos
    raise ValueError("varint overflow")

def fields(data):
    pos = 0
    while pos < len(data):
        tag, pos = read_varint(data, pos)
        number, wire = tag >> 3, tag & 7
        if not number or number > 0x1fffffff:
            raise ValueError("invalid protobuf field")
        if wire == 0:
            value, pos = read_varint(data, pos)
        elif wire == 2:
            size, pos = read_varint(data, pos)
            end = pos + size
            if end > len(data):
                raise ValueError("truncated protobuf field")
            value = data[pos:end]
            pos = end
        elif wire in (1, 5):
            end = pos + (8 if wire == 1 else 4)
            if end > len(data):
                raise ValueError("truncated fixed field")
            value = data[pos:end]
            pos = end
        else:
            raise ValueError("unsupported protobuf wire type")
        yield number, wire, value

def bfield(number, value):
    return varint(number << 3 | 2) + varint(len(value)) + value

def load_domains(raw):
    result = []
    for line in raw.decode("utf-8-sig").splitlines():
        d = line.strip().lower()
        if not d or d.startswith("#"):
            continue
        if d.startswith(KEYWORD_PREFIX):
            keyword = d[len(KEYWORD_PREFIX):]
            if (not KEYWORD_MIN <= len(keyword) <= 63
                    or not LABEL.fullmatch(keyword)
                    or not any("a" <= c <= "z" for c in keyword)):
                raise ValueError("invalid keyword: use 4–63 ASCII letters, digits or hyphens, including a letter; no wildcard or dots")
            if d not in result:
                result.append(d)
            continue
        if not d.isascii() or len(d) > 253:
            raise ValueError("invalid domain; IDN must use punycode")
        labels = d.split(".")
        if len(labels) < 2 or not any("a" <= c <= "z" for c in labels[-1]):
            raise ValueError("use fully-qualified domains, not IPs or TLDs")
        if not all(LABEL.fullmatch(s) for s in labels):
            raise ValueError("invalid domain label (no wildcards, URLs or prefixes)")
        if d not in result:
            result.append(d)
    if not 1 <= len(result) <= 1000:
        raise ValueError("rule list must contain 1–1000 unique domains or keywords")
    return sorted(result)

def scan_database(data):
    entries = {}
    for number, wire, value in fields(data):
        if (number, wire) != (1, 2):
            raise ValueError("unexpected GeoSiteList field")
        code = []
        count = 0
        for sub, kind, payload in fields(value):
            if (sub, kind) == (1, 2):
                code.append(payload.decode("ascii").upper())
            elif (sub, kind) == (2, 2):
                count += 1
        if len(code) != 1 or not code[0] or code[0] in entries:
            raise ValueError("empty, ambiguous or duplicate GeoSite category")
        entries[code[0]] = (count, value)
    return entries

def category(domains):
    # Xray common/geodata/geodat.proto: Domain.type = 1, value = 2.
    # Domain (root-domain matching) = 2; Substr (keyword) = 0.
    # Preserve the exact encoding of all existing plain domain entries.
    entry = bfield(1, CODE.encode("ascii"))
    for d in domains:
        if d.startswith(KEYWORD_PREFIX):
            kind, value = 0, d[len(KEYWORD_PREFIX):]
        else:
            kind, value = 2, d
        domain = varint(1 << 3) + varint(kind) + bfield(2, value.encode("ascii"))
        entry += bfield(2, domain)
    return bfield(1, entry)

def build(base, domains):
    original = scan_database(base)
    if not REQUIRED <= set(original):
        raise ValueError("upstream is missing required standard categories")
    if CODE in original:
        raise ValueError("upstream already contains the managed category")
    output = base + category(domains)
    final = scan_database(output)
    if final.pop(CODE)[0] != len(domains) or final != original:
        raise ValueError("output verification failed")
    return output, len(original)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=pathlib.Path, required=True)
    parser.add_argument("--checksum", type=pathlib.Path, required=True)
    parser.add_argument("--list", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    args = parser.parse_args()
    base = read_limited(args.base, MAX_BASE)
    checksum = read_limited(args.checksum, 4096).decode("ascii").split()
    if not checksum or not re.fullmatch(r"[a-fA-F0-9]{64}", checksum[0]):
        raise ValueError("invalid upstream SHA256 file")
    digest = hashlib.sha256(base).hexdigest()
    if digest != checksum[0].lower():
        raise ValueError("upstream SHA256 mismatch")
    domains = load_domains(read_limited(args.list, MAX_LIST))
    merged, original_count = build(base, domains)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    (out / "geosite.dat").write_bytes(merged)
    (out / "geosite.dat.sha256sum").write_text(hashlib.sha256(merged).hexdigest() + "  geosite.dat\n", encoding="ascii")
    (out / "ru-extra.txt").write_text("\n".join(domains) + "\n", encoding="ascii")
    print(f"Verified {original_count} unchanged upstream categories; {CODE}: {len(domains)} rule(s)")
    for domain in domains:
        print(domain)

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, UnicodeError) as error:
        print(f"[STOP] {error}", file=sys.stderr)
        sys.exit(1)
