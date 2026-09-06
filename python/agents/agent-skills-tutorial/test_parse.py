import pathlib
import zipfile
import yaml

def extract_metadata(path):
    content = ""
    if path.is_file() and path.suffix == ".zip":
        with zipfile.ZipFile(path, 'r') as z:
            if "SKILL.md" in z.namelist():
                content = z.read("SKILL.md").decode("utf-8")
    elif path.is_dir():
        skill_md = path / "SKILL.md"
        if skill_md.exists():
            with open(skill_md, "r") as f:
                content = f.read()
                
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            try:
                metadata = yaml.safe_load(parts[1])
                return metadata.get("name"), metadata.get("description")
            except Exception as e:
                print(f"Failed to parse YAML frontmatter in {path}: {e}")
    return None, None

path = pathlib.Path("/Users/theodoregamester/code_dev/adk-samples/python/agents/agent-skills-tutorial/skills/maternal-health-hypertension-risk/skill.zip")
print(extract_metadata(path))
