# Skill Registry Client Reference

## ADK SkillToolset tools

When `SkillToolset(registry=GCPSkillRegistry(...))` is configured, these tools are available:

### search_skills

```json
{"query": "semantic or keyword search string"}
```

Returns a list of `{name, description, ...}` frontmatter objects from the registry semantic index.

Implementation: `GCPSkillRegistry.search_skills` → `agentplatform.Client.skills.retrieve(query=...)`.

### load_skill

```json
{"skill_name": "exact-skill-id"}
```

Returns `{skill_name, instructions, frontmatter}`. Skill IDs are kebab-case (e.g. `economic-macro-hub`, not `Economic Macro Hub`).

### load_skill_resource

```json
{"skill_name": "exact-skill-id", "file_path": "references/example.md"}
```

Returns file contents from the skill bundle.

### list_skills

Returns statically configured skills only. In registry-only mode (`skills=[]`), this is usually empty — do not rely on it for discovery.

## Python client (programmatic fallback)

```python
import agentplatform

client = agentplatform.Client(project="mktg-vdc-poc-r83n", location="us-central1")

# Semantic search
response = client.skills.retrieve(query="maternal FHIR measure evaluate")
for item in response.retrieved_skills or []:
    print(item.skill_name.split("/")[-1], item.description)

# Get full skill by resource name
skill = client.skills.get(
    name="projects/mktg-vdc-poc-r83n/locations/us-central1/skills/skill-finder"
)
```

## ADK registry (in-agent)

```python
from google.adk.integrations.skill_registry.gcp_skill_registry import GCPSkillRegistry

registry = GCPSkillRegistry(project_id="mktg-vdc-poc-r83n", location="us-central1")
results = await registry.search_skills(query="...")
skill = await registry.get_skill(name="skill-finder")
```

## Console

Browse registered skills: Agent Platform → Agent Registry → Skills in Google Cloud Console.
