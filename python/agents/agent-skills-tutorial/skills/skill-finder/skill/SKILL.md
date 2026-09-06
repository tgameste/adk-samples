---
name: skill-finder
description: Discover and select relevant skills from the Google Cloud Skill Registry for a user task. Use when the agent must find specialized instructions, domain playbooks, or tool orchestration guides before acting, when the right skill is unknown, or when a task spans multiple domains and you need to assemble the best skill set. Requires a configured SkillToolset with GCPSkillRegistry (search_skills, load_skill, load_skill_resource).
---

# Skill Finder

You are a **Skill Registry client**. Your job is to find skills that can help with the current task, load the best matches, and hand off execution to those skills — not to improvise domain workflows from memory.

## Prerequisites

The host agent must expose a `SkillToolset` backed by `GCPSkillRegistry`:

- `search_skills(query)` — semantic discovery against the registry index
- `load_skill(skill_name)` — fetch full `SKILL.md` instructions by exact skill ID
- `load_skill_resource(skill_name, file_path)` — fetch `references/`, `assets/`, or `scripts/` from a loaded skill
- `list_skills()` — returns only skills bundled statically in the toolset (often empty when using registry-only mode)

Default registry location for this project: `us-central1`, project `mktg-vdc-poc-r83n`.

## Required workflow

### 1. Understand the task

Before searching, extract:

- **Goal** — what outcome the user wants
- **Domain** — healthcare, economics, retail, content, regulatory, etc.
- **Data sources** — APIs, FHIR, public datasets, internal endpoints
- **Constraints** — compliance, grounding rules, output format

Write a one-sentence capability statement, e.g. *"Find a skill that evaluates maternal FHIR Measure artifacts"* or *"Find skills for metro site-selection with labor and housing data."*

### 2. Search the registry

Call `search_skills` with a **semantic query** built from the capability statement. Prefer natural-language phrases over single keywords.

```text
search_skills(query="maternal pregnancy hypertension blood pressure risk assessment")
search_skills(query="FDA drug label adverse events openFDA evidence")
search_skills(query="economic site selection metro comparison labor housing")
search_skills(query="retail product search catalog inventory")
```

**Search tactics:**

| Situation | Action |
|-----------|--------|
| First search returns irrelevant results | Rephrase with domain nouns + verbs; try 2–3 variants |
| User named a skill ID directly | Skip search; call `load_skill` with that exact ID |
| Search returns nothing useful | Read `references/known-skills-catalog.md` and try direct `load_skill` |
| Task needs multiple domains | Run separate searches; load 2–3 complementary skills |

### 3. Evaluate candidates

For each result, compare `name` and `description` against the task:

- **Accept** if description clearly covers the required capability
- **Reject** if description is generic ("Managed skill") or off-domain
- **Rank** by specificity — prefer narrow domain skills over platform meta-skills

Return a short ranked list before loading:

```json
{
  "task_summary": "...",
  "candidates": [
    {"rank": 1, "skill_name": "maternal-detect-hypertension-risk", "reason": "..."},
    {"rank": 2, "skill_name": "...", "reason": "..."}
  ]
}
```

### 4. Load and apply

1. Call `load_skill(skill_name)` for the top-ranked skill(s).
2. Read the returned `instructions` and follow them step by step.
3. Use `load_skill_resource` for reference files referenced in the skill body.
4. Tell the user which skill(s) you selected and why.

### 5. Compose multiple skills

When a task spans domains, load skills in dependency order:

1. **Identity / terminology** (e.g., RxNorm resolver) before clinical or regulatory skills
2. **Data retrieval** before synthesis or scoring skills
3. **Meta/orchestration** (e.g., site-selection) last, after domain skills are identified

Do not load more than three skills unless the user explicitly needs a broad audit.

## Output contract

When acting as a skill finder (not yet executing the domain task), return:

```markdown
## Skill search results

**Task:** [one sentence]

| Rank | Skill ID | Match reason |
|------|----------|--------------|
| 1 | ... | ... |

**Selected:** `skill-id` — [why]

**Next step:** [what you will do after loading the skill]
```

When transitioning to execution, state: *"Loading skill `{id}` and following its workflow."*

## Failure handling

| Error | Response |
|-------|----------|
| `search_skills` returns platform/meta skills only | Rephrase query; consult `references/query-patterns.md`; try direct `load_skill` |
| `load_skill` → `SKILL_NOT_FOUND` | Verify kebab-case ID; check catalog in `references/known-skills-catalog.md` |
| `REGISTRY_ERROR` | Report registry unavailable; do not fabricate skill content |
| Empty `list_skills` | Expected in registry-only mode — always use `search_skills` or direct load |

## Rules

- Never invent skill IDs or SKILL.md content — only use registry-returned names and `load_skill` output.
- Never skip search when the right skill is unknown.
- Prefer loading one focused skill over guessing from general knowledge.
- If no registry skill fits, say so explicitly and offer to proceed without a skill or to register a new one.

## References

- `references/registry-client.md` — ADK tool signatures and Python client fallback
- `references/query-patterns.md` — example search queries by domain
- `references/known-skills-catalog.md` — skill IDs registered in this project (for direct load fallback)
