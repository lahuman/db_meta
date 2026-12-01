"""Convert a Ministry of the Interior and Safety public standards workbook."""
import argparse
import gzip
import hashlib
import json
import re
from pathlib import Path

from openpyxl import load_workbook


def value(cell):
    return "" if cell in (None, "-") else str(cell).strip()


def aliases(cell):
    return list(dict.fromkeys(part.strip() for part in re.split(r"[,;\n]+", value(cell)) if part.strip()))


def notes(fields):
    return "\n".join(f"{label} · {value(cell)}" for label, cell in fields if value(cell))


def rows(workbook, sheet, count):
    numbered = [row for row in workbook[sheet].iter_rows(min_row=2, values_only=True) if isinstance(row[0], int)]
    if [row[0] for row in numbered] != list(range(1, count + 1)):
        raise ValueError(f"Unexpected row numbers in {sheet}")
    return numbered


def word(row):
    _, name, abbr, english, definition, type_word, _, synonym, forbidden, *_ = row
    return {"name": value(name), "definition": value(definition), "abbreviation": value(abbr).lower(),
            "english_name": value(english), "is_type_word": type_word == "Y", "synonyms": aliases(synonym),
            "forbidden_aliases": {alias: f"공통표준단어 {name} 사용" for alias in aliases(forbidden)}}


def domain(row):
    _, group, category, name, definition, data_type, size, digits, storage, display, unit, allowed, edition, *_ = row
    attrs = {}
    if data_type in {"CHAR", "VARCHAR"}:
        logical, physical = "STRING", f"{data_type.lower()}({int(size)})"
        attrs = {"length": int(size), "length_unit": "CHAR"}
    elif data_type == "NUMERIC":
        scale = int(digits) if value(digits) else 0
        logical, physical = "DECIMAL", f"numeric({int(size)},{scale})"
        attrs = {"precision": int(size), "scale": scale}
    elif data_type == "DATETIME":
        logical, physical = "LOCAL_DATETIME", "timestamp(0) without time zone"
    else:
        raise ValueError(f"Unmapped data type {data_type!r}")
    return {"name": value(name), "definition": value(definition), "logical_type": logical, **attrs,
            "allowed_values": ["Y", "N"] if name in {"여부C1", "유무C1"} else [],
            "format_description": notes([
                ("그룹", group), ("분류", category), ("원본 데이터 타입", data_type), ("저장 형식", storage),
                ("표현 형식", display), ("단위", unit), ("허용값 안내", allowed), ("제정차수", edition),
            ]),
            "mappings": [{"dbms": "postgresql", "verified_version": "17", "physical_type": physical, "verification": "VERIFIED"}]}


def term(row):
    _, name, definition, abbr, domain_name, allowed, storage, display, code, owner, synonym, edition, *_ = row
    return {"name": value(name), "definition": value(definition), "physical_name": value(abbr).lower(),
            "domain": value(domain_name), "synonyms": aliases(synonym),
            "usage_notes": notes([
                ("원본 물리명", abbr), ("저장 형식", storage), ("표현 형식", display), ("허용값 안내", allowed),
                ("행정표준코드", code), ("소관기관", owner), ("제정차수", edition),
            ])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--counts", type=int, nargs=3, metavar=("TERMS", "WORDS", "DOMAINS"),
                        help="공고에 나온 현행 용어·단어·도메인 전체 건수")
    args = parser.parse_args()
    with args.workbook.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
    workbook = load_workbook(args.workbook, read_only=True, data_only=True)
    try:
        term_count, word_count, domain_count = args.counts or (13159, 3280, 126)
        seed = {
            "workbook_sha256": checksum,
            "terms": [term(row) for row in rows(workbook, "공통표준용어", term_count)],
            "words": [word(row) for row in rows(workbook, "공통표준단어", word_count)],
            "domains": [domain(row) for row in rows(workbook, "공통표준도메인", domain_count)],
        }
        if args.counts:
            seed["counts"] = {"terms": term_count, "words": word_count, "domains": domain_count}
    finally:
        workbook.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    contents = (json.dumps(seed, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    args.output.write_bytes(contents if args.output.suffix == ".json" else gzip.compress(contents, mtime=0))
    print(checksum)


if __name__ == "__main__":
    main()
