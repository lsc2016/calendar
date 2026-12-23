"""Build a private study pack with only Python standard libraries."""
import argparse
import base64
import fnmatch
import gzip
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

SECTIONS = ("안내", "상편", "하편")
LIMIT = 30 * 1024 * 1024
IMAGE_LINK = re.compile(r"!\[[^\]\n]*\]\(([^)\n]+)\)")
IMAGE_TYPES = {
    ".webp": ("webp", lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP"),
    ".png": ("png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".gif": ("gif", lambda data: data.startswith((b"GIF87a", b"GIF89a"))),
    ".svg": ("svg+xml", lambda data: b"<svg" in data[:4096]),
}


def external_image(path):
    return re.match(r"^(?:https?:|data:|//)", path, re.I) is not None


def collect_images(folder, relative, markdown, assets):
    for match in IMAGE_LINK.finditer(markdown):
        link = match[1].strip()
        if external_image(link):
            continue
        path = Path(link)
        if path.is_absolute() or PureWindowsPath(link).drive or "\\" in link:
            raise ValueError(f"그림 경로가 자료팩 밖이에요: {link}")
        source = folder / relative.parent / path
        try:
            source.resolve().relative_to(folder.resolve())
        except ValueError:
            raise ValueError(f"그림 경로가 자료팩 밖이에요: {link}") from None
        # Keep the link's normalized lexical path so the reader can find it.
        key = Path(os.path.normpath(str(relative.parent / path))).as_posix()
        if key == ".." or key.startswith("../"):
            raise ValueError(f"그림 경로가 자료팩 밖이에요: {link}")
        if key in assets:
            continue
        image_type = IMAGE_TYPES.get(path.suffix.lower())
        if image_type is None:
            raise ValueError(f"지원하지 않는 그림 종류예요: {link}")
        data = source.read_bytes()
        mime, valid = image_type
        if not valid(data):
            raise ValueError(f"그림 내용과 확장자가 달라요: {link}")
        assets[key] = f"data:image/{mime};base64," + base64.b64encode(data).decode("ascii")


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
    assets = {}
    ids = set()
    for relative in paths:
        doc_id = relative.with_suffix("").as_posix()
        if doc_id in ids:
            raise ValueError(f"문서 id가 겹쳐요: {doc_id}")
        ids.add(doc_id)
        markdown = (folder / relative).read_text(encoding="utf-8-sig")
        collect_images(folder, relative, markdown, assets)
        heading = re.search(r"^#\s+(.+)$", markdown, re.M)
        documents.append({
            "id": doc_id, "section": section_for(relative, rules),
            "order": len(documents) + 1,
            "title": heading[1].strip() if heading and heading[1].strip() else relative.stem,
            "markdown": markdown,
        })
    pack = {
        "format": "yyhcal.studypack", "version": 1, "title": title,
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "documents": documents,
    }
    if assets:
        pack["assets"] = assets
    return pack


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
    external = sum(external_image(match[1].strip()) for doc in pack["documents"]
                   for match in IMAGE_LINK.finditer(doc["markdown"]))
    print(f"문서 {len(pack['documents'])}개 · " +
          " · ".join(f"{section} {counts[section]}개" for section in SECTIONS) +
          f" · 출력 {len(data):,} 바이트 · 그림 {len(pack.get('assets', {}))}개"
          f" · 묶지 않은 바깥 그림 {external}개")


if __name__ == "__main__":
    main()
