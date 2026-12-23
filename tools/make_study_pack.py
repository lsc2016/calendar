"""Build a private study pack with only Python standard libraries."""
import argparse
import fnmatch
import gzip
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SECTIONS = ("안내", "상편", "하편")
LIMIT = 30 * 1024 * 1024


def section_for(relative, rules):
    for pattern, section in rules:
        if fnmatch.fnmatchcase(relative.as_posix(), pattern):
            return section
    for part in relative.parts:
        for section, alias in zip(SECTIONS, ("guide", "part1", "part2")):
            if section in part or alias in part.lower():
                return section
    return "안내"


def sort_key(relative):
    match = re.match(r"\d+", relative.name)
    return (int(match[0]) if match else float("inf"),
            relative.name.casefold(), relative.as_posix())


def build_pack(folder, title, rules=()):
    if not folder.is_dir():
        raise ValueError(f"폴더가 없어요: {folder}")
    paths = sorted((path.relative_to(folder) for path in folder.rglob("*.md")
                    if path.is_file()), key=sort_key)
    if not paths:
        raise ValueError(".md 파일이 없어요")
    documents = []
    ids = set()
    for relative in paths:
        doc_id = relative.with_suffix("").as_posix()
        if doc_id in ids:
            raise ValueError(f"문서 id가 겹쳐요: {doc_id}")
        ids.add(doc_id)
        markdown = (folder / relative).read_text(encoding="utf-8-sig")
        heading = re.search(r"^#\s+(.+)$", markdown, re.M)
        documents.append({
            "id": doc_id, "section": section_for(relative, rules),
            "order": len(documents) + 1,
            "title": heading[1].strip() if heading and heading[1].strip() else relative.stem,
            "markdown": markdown,
        })
    return {
        "format": "yyhcal.studypack", "version": 1, "title": title,
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "documents": documents,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--title")
    parser.add_argument("--gzip", action="store_true")
    parser.add_argument("--section", action="append", default=[], metavar="무늬=구역")
    args = parser.parse_args()
    rules = []
    for rule in args.section:
        pattern, sep, section = rule.rpartition("=")
        if not sep or not pattern or section not in SECTIONS:
            parser.error(f"구역 규칙이 틀려요: {rule}")
        rules.append((pattern, section))
    try:
        title = args.title if args.title is not None else args.folder.resolve().name
        if not title.strip():
            raise ValueError("자료팩 제목이 비어 있어요")
        pack = build_pack(args.folder, title, rules)
        data = json.dumps(pack, ensure_ascii=False, indent=2).encode("utf-8")
        if len(data) > LIMIT:
            raise ValueError("자료팩은 압축 전 30MB 이하여야 해요")
        if args.gzip or args.output.suffix.lower() == ".gz":
            data = gzip.compress(data)
        args.output.write_bytes(data)
    except (OSError, UnicodeError, ValueError) as error:
        parser.exit(1, f"오류: {error}\n")
    counts = Counter(doc["section"] for doc in pack["documents"])
    print(f"문서 {len(pack['documents'])}개 · " +
          " · ".join(f"{section} {counts[section]}개" for section in SECTIONS) +
          f" · 출력 {len(data):,} 바이트")


if __name__ == "__main__":
    main()
