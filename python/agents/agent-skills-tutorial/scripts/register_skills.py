import os
import pathlib
import tempfile
import zipfile
import yaml
import agentplatform
from google.genai.errors import ClientError

PROJECT_ID = "mktg-vdc-poc-r83n"
LOCATION = "us-central1"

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

def register_skill(client, skill_id, display_name, description, local_path):
    print(f"Registering skill: {skill_id} from {local_path}...")
    try:
        skill = client.skills.create(
            skill_id=skill_id,
            display_name=display_name,
            description=description,
            config={
                "local_path": str(local_path),
            },
        )
        print(f"Successfully registered: {skill.name}")
    except ClientError as e:
        # The registry surfaces a duplicate skill_id as a google-genai
        # ClientError, not google.api_core AlreadyExists, so match on status.
        if e.code != 409 or getattr(e, "status", None) != "ALREADY_EXISTS":
            print(f"Failed to register {skill_id}: {e}")
            return
        print(f"Skill {skill_id} already exists. Updating...")
        update_skill(client, skill_id, display_name, description, local_path)
    except Exception as e:
        print(f"Failed to register {skill_id}: {e}")


def update_skill(client, skill_id, display_name, description, local_path):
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
    except Exception as e:
        print(f"Failed to update {skill_id}: {e}")

def create_inline_skill_dir(base_dir, name, description, instructions, references=None):
    skill_dir = base_dir / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    
    skill_md_content = f"""---
name: {name}
description: {description}
---

{instructions}
"""
    with open(skill_dir / "SKILL.md", "w") as f:
        f.write(skill_md_content)
        
    if references:
        ref_dir = skill_dir / "references"
        ref_dir.mkdir(exist_ok=True)
        for ref_name, ref_content in references.items():
            with open(ref_dir / ref_name, "w") as f:
                f.write(ref_content)
                
    return skill_dir

def main():
    client = agentplatform.Client(project=PROJECT_ID, location=LOCATION)
    
    skills_dir = pathlib.Path(__file__).parent.parent / "app" / "skills"
    
    # 1. Register file-based skills
    register_skill(
        client=client,
        skill_id="blog-writer",
        display_name="Blog Writer",
        description="Writing structure and style guide for blog posts.",
        local_path=skills_dir / "blog-writer"
    )
    
    register_skill(
        client=client,
        skill_id="content-research-writer",
        display_name="Content Research Writer",
        description="Research methodology for blog posts.",
        local_path=skills_dir / "content-research-writer"
    )
    
    # 2. Register inline skills by writing them to a temp directory first
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = pathlib.Path(temp_dir)
        
        seo_desc = "SEO optimization checklist for blog posts. Covers title tags, meta descriptions, heading structure, keyword placement, and readability best practices."
        seo_inst = (
            "When optimizing a blog post for SEO, check each item:\n\n"
            "1. **Title**: 50-60 chars, primary keyword near the start\n"
            "2. **Meta description**: 150-160 chars, includes a call-to-action\n"
            "3. **Headings**: H2/H3 hierarchy, keywords in 2-3 headings\n"
            "4. **First paragraph**: Primary keyword in first 100 words\n"
            "5. **Keyword density**: 1-2%, never forced or awkward\n"
            "6. **Paragraphs**: 2-3 sentences max, use bullet lists often\n"
            "7. **Links**: 2-3 internal + 3-5 external to authoritative sources\n"
            "8. **Images**: Alt text with keywords, compressed, descriptive names\n"
            "9. **URL slug**: Short, keyword-rich, hyphenated\n\n"
            "Review the content against each item and suggest specific improvements."
        )
        seo_dir = create_inline_skill_dir(temp_path, "seo-checklist", seo_desc, seo_inst)
        register_skill(
            client=client,
            skill_id="seo-checklist",
            display_name="SEO Checklist",
            description=seo_desc,
            local_path=seo_dir
        )
        
        creator_desc = "Creates new ADK-compatible skill definitions from requirements. Generates complete SKILL.md files following the Agent Skills specification at agentskills.io."
        creator_inst = (
            "When asked to create a new skill, generate a complete SKILL.md file.\n\n"
            "Read `references/skill-spec.md` for the format specification.\n"
            "Read `references/example-skill.md` for a working example.\n\n"
            "Follow these rules:\n"
            "1. Name must be kebab-case, max 64 characters\n"
            "2. Description must be under 1024 characters\n"
            "3. Instructions should be clear, step-by-step\n"
            "4. Reference files in references/ for detailed domain knowledge\n"
            "5. Keep SKILL.md under 500 lines — put details in references/\n"
            "6. Output the complete file content the user can save directly\n"
        )
        creator_refs = {
            "skill-spec.md": (
                "# Agent Skills Specification (agentskills.io)\n\n"
                "## SKILL.md Format\n"
                "Every skill directory must contain a SKILL.md file.\n\n"
                "### Frontmatter (YAML)\n"
                "```yaml\n"
                "---\n"
                "name: my-skill-name          # kebab-case, max 64 chars\n"
                "description: What this skill does.  # max 1024 chars\n"
                "---\n"
                "```\n\n"
                "### Body (Markdown)\n"
                "The body contains the skill instructions. Write clear,\n"
                "step-by-step instructions the agent will follow.\n\n"
                "### Directory Structure\n"
                "```\n"
                "my-skill-name/\n"
                "  SKILL.md           # Required: metadata + instructions\n"
                "  references/        # Optional: detailed reference docs\n"
                "  assets/            # Optional: templates, data files\n"
                "  scripts/           # Optional: executable scripts\n"
                "```\n\n"
                "### Key Rules\n"
                "- Directory name MUST match the `name` field in frontmatter\n"
                "- Name must be kebab-case: ^[a-z0-9]+(-[a-z0-9]+)*$\n"
                "- Description is what the LLM uses to decide when to load the skill\n"
                "- Keep instructions actionable — tell the agent WHAT to do\n"
                "- Use `load_skill_resource` references for detailed docs\n"
            ),
            "example-skill.md": (
                "# Example: Code Review Skill\n\n"
                "```markdown\n"
                "---\n"
                "name: code-review\n"
                "description: Reviews Python code for correctness, style, "
                "and performance. Checks for common bugs, PEP 8 compliance, "
                "and suggests optimizations.\n"
                "---\n\n"
                "# Code Review Instructions\n\n"
                "When asked to review code:\n\n"
                "## Step 1: Read the Guidelines\n"
                "Use `load_skill_resource` to read `references/review-checklist.md`.\n\n"
                "## Step 2: Analyze\n"
                "Check the code against each item in the checklist.\n\n"
                "## Step 3: Report\n"
                "Provide findings organized by severity:\n"
                "- **Critical**: Bugs, security issues\n"
                "- **Warning**: Style violations, performance concerns\n"
                "- **Info**: Suggestions for improvement\n"
                "```\n"
            ),
        }
        creator_dir = create_inline_skill_dir(temp_path, "skill-creator", creator_desc, creator_inst, creator_refs)
        register_skill(
            client=client,
            skill_id="skill-creator",
            display_name="Skill Creator",
            description=creator_desc,
            local_path=creator_dir
        )

    # 3. Register all skills in the root skills directory
    additional_skills_dir = pathlib.Path(__file__).parent.parent / "skills"
    
    # Also check the global skills directory
    global_skills_dir = pathlib.Path(__file__).parent.parent.parent.parent.parent / "skills"
    
    directories_to_scan = [additional_skills_dir]
    
    # Add retail skills
    retail_skills_dir = global_skills_dir / "retail"
    if retail_skills_dir.exists():
        directories_to_scan.append(retail_skills_dir)
        
    for scan_dir in directories_to_scan:
        if scan_dir.exists() and scan_dir.is_dir():
            print(f"\nScanning {scan_dir} for additional skills...")
            for item in scan_dir.iterdir():
                if item.is_dir():
                    local_path = None
                    if (item / "skill.zip").exists():
                        local_path = item / "skill.zip"
                    elif (item / "SKILL.md").exists():
                        local_path = item
                        
                    if local_path:
                        skill_id, description = extract_metadata(local_path)
                        if not skill_id:
                            skill_id = item.name
                        display_name = skill_id.replace("-", " ").title()
                        
                        if local_path.is_file() and local_path.suffix == ".zip":
                            with tempfile.TemporaryDirectory() as temp_dir:
                                with zipfile.ZipFile(local_path, 'r') as z:
                                    z.extractall(temp_dir)
                                register_skill(
                                    client=client,
                                    skill_id=skill_id,
                                    display_name=display_name,
                                    description=description or f"Skill {display_name}",
                                    local_path=pathlib.Path(temp_dir)
                                )
                        else:
                            register_skill(
                                client=client,
                                skill_id=skill_id,
                                display_name=display_name,
                                description=description or f"Skill {display_name}",
                                local_path=local_path
                            )

if __name__ == "__main__":
    main()
