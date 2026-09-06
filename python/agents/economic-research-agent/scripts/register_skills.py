#!/usr/bin/env python3
"""Register Economic Research Agent skills to the GCP Skill Registry."""

from __future__ import annotations

import os
import pathlib
import tempfile
import zipfile

import agentplatform
import yaml
from google.genai.errors import ClientError

PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "mktg-vdc-poc-r83n")
LOCATION = os.environ.get("SKILL_REGISTRY_LOCATION", "us-central1")
SKILLS_ROOT = pathlib.Path(__file__).parent.parent / "skills"


def extract_metadata(path: pathlib.Path) -> tuple[str | None, str | None]:
    content = ""
    if path.is_file() and path.suffix == ".zip":
        with zipfile.ZipFile(path) as zf:
            if "SKILL.md" in zf.namelist():
                content = zf.read("SKILL.md").decode("utf-8")
    elif path.is_dir():
        skill_md = path / "SKILL.md"
        if skill_md.exists():
            content = skill_md.read_text(encoding="utf-8")

    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            try:
                metadata = yaml.safe_load(parts[1]) or {}
                return metadata.get("name"), metadata.get("description")
            except yaml.YAMLError as exc:
                print(f"Failed to parse YAML frontmatter in {path}: {exc}")
    return None, None


def update_skill(
    client: agentplatform.Client,
    skill_id: str,
    display_name: str,
    description: str,
    local_path: pathlib.Path,
) -> None:
    try:
        skill = client.skills.update(
            name=f"projects/{PROJECT_ID}/locations/{LOCATION}/skills/{skill_id}",
            config={
                "display_name": display_name,
                "description": description,
                "local_path": str(local_path),
            },
        )
        print(f"Successfully updated: {skill.name}")
    except Exception as exc:
        print(f"Failed to update {skill_id}: {exc}")


def register_skill(
    client: agentplatform.Client,
    skill_id: str,
    display_name: str,
    description: str,
    local_path: pathlib.Path,
) -> None:
    print(f"Registering skill: {skill_id} from {local_path}...")
    try:
        skill = client.skills.create(
            skill_id=skill_id,
            display_name=display_name,
            description=description,
            config={"local_path": str(local_path)},
        )
        print(f"Successfully registered: {skill.name}")
    except ClientError as exc:
        if exc.code != 409 or getattr(exc, "status", None) != "ALREADY_EXISTS":
            print(f"Failed to register {skill_id}: {exc}")
            return
        print(f"Skill {skill_id} already exists. Updating...")
        update_skill(client, skill_id, display_name, description, local_path)
    except Exception as exc:
        print(f"Failed to register {skill_id}: {exc}")


def main() -> None:
    client = agentplatform.Client(project=PROJECT_ID, location=LOCATION)
    registered = 0

    for item in sorted(SKILLS_ROOT.iterdir()):
        if not item.is_dir():
            continue

        local_path: pathlib.Path | None = None
        if (item / "skill.zip").exists():
            local_path = item / "skill.zip"
        elif (item / "skill" / "SKILL.md").exists():
            local_path = item / "skill"

        if local_path is None:
            continue

        skill_id, description = extract_metadata(local_path)
        if not skill_id:
            skill_id = item.name
        display_name = skill_id.replace("-", " ").title()

        if local_path.is_file() and local_path.suffix == ".zip":
            with tempfile.TemporaryDirectory() as temp_dir:
                with zipfile.ZipFile(local_path) as zf:
                    zf.extractall(temp_dir)
                register_skill(
                    client=client,
                    skill_id=skill_id,
                    display_name=display_name,
                    description=description or f"Skill {display_name}",
                    local_path=pathlib.Path(temp_dir),
                )
        else:
            register_skill(
                client=client,
                skill_id=skill_id,
                display_name=display_name,
                description=description or f"Skill {display_name}",
                local_path=local_path,
            )
        registered += 1

    print(f"\nProcessed {registered} skill(s) in {LOCATION}.")


if __name__ == "__main__":
    main()
