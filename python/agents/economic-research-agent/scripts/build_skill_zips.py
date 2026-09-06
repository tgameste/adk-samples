#!/usr/bin/env python3
"""Package each skill/ subdirectory into a skill.zip archive."""

from __future__ import annotations

import pathlib
import zipfile

SKILLS_ROOT = pathlib.Path(__file__).parent.parent / "skills"


def build_zip(skill_dir: pathlib.Path) -> pathlib.Path:
    source = skill_dir / "skill"
    if not source.is_dir():
        raise FileNotFoundError(f"Missing skill source directory: {source}")

    zip_path = skill_dir / "skill.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(source).as_posix())
    return zip_path


def main() -> None:
    built = 0
    for item in sorted(SKILLS_ROOT.iterdir()):
        if not item.is_dir():
            continue
        if not (item / "skill" / "SKILL.md").exists():
            print(f"SKIP {item.name}: no skill/SKILL.md")
            continue
        zip_path = build_zip(item)
        print(f"Built {zip_path}")
        built += 1
    print(f"\nPackaged {built} skill(s).")


if __name__ == "__main__":
    main()
