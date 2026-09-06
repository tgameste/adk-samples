"""Blog Skills Agent — Demonstrates 4 ways to use ADK Skills.

This agent showcases:
  1. Inline skills (models.Skill) — SEO checklist defined in code
  2. File-based skills (load_skill_from_dir) — Blog writer loaded from directory
  3. External skills — Content research skill loaded from a downloaded repo
  4. Meta skills — A skill-creator that generates new SKILL.md definitions
"""

import pathlib

from google.adk import Agent
from google.adk.apps import App
from google.adk.integrations.skill_registry.gcp_skill_registry import GCPSkillRegistry
from google.adk.tools.skill_toolset import SkillToolset

# ---------------------------------------------------------------------------
# Assemble: Package all skills into a single SkillToolset
# The toolset auto-registers list_skills, load_skill, and load_skill_resource
# We use GCPSkillRegistry to load skills dynamically from the cloud
# ---------------------------------------------------------------------------
registry = GCPSkillRegistry(
    project_id="mktg-vdc-poc-r83n",
    location="us-central1"
)

skill_toolset = SkillToolset(
    registry=registry,
    skills=[] # Skills are now loaded from the registry
)

root_agent = Agent(
    model="gemini-3.7-flash",
    name="blog_skills_agent",
    description="A blog-writing agent powered by reusable skills.",
    instruction=(
        "You are a blog-writing assistant with specialized skills.\n\n"
        "You have four skills available:\n"
        "- **seo-checklist**: SEO optimization rules (load for SEO review)\n"
        "- **blog-writer**: Writing structure and style guide (load for writing)\n"
        "- **content-research-writer**: Research methodology (load for research)\n"
        "- **skill-creator**: Generate new skill definitions (load to create skills)\n\n"
        "When the user asks you to write, research, or optimize a blog post:\n"
        "1. Load the relevant skill(s) to get detailed instructions\n"
        "2. Use `load_skill_resource` to access reference materials\n"
        "3. Follow the skill's step-by-step instructions\n"
        "4. Apply multiple skills together when appropriate\n\n"
        "When the user asks you to create a new skill:\n"
        "1. Load the skill-creator skill\n"
        "2. Read the specification and example references\n"
        "3. Generate a complete SKILL.md that follows the spec\n\n"
        "Always explain which skill you're using and why."
    ),
    tools=[skill_toolset],
)

app = App(
    root_agent=root_agent,
    name="app",
)
