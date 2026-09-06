# Skill Search Query Patterns

Use these as starting points for `search_skills`. Adapt with user-specific nouns.

## Healthcare / FHIR

| Task signal | Example query |
|-------------|---------------|
| Hypertension in pregnancy | `maternal blood pressure preeclampsia pregnancy risk` |
| FHIR Measure evaluation | `FHIR evaluate-measure maternal quality indicator` |
| PlanDefinition guidelines | `apply maternal PlanDefinition guideline pregnancy` |
| ActivityDefinition | `maternal ActivityDefinition apply patient context` |
| CQL Library evaluation | `evaluate FHIR Library CQL maternal care` |
| Medication terminology | `resolve medication RxNorm concept code` |
| FDA drug evidence | `FDA label adverse events openFDA drug evidence` |

## Economic research / site selection

| Task signal | Example query |
|-------------|---------------|
| Macro comparison | `regional GDP unemployment FRED macro economic` |
| Labor market | `wages union talent pipeline labor market BLS` |
| Housing affordability | `HUD fair market rent housing affordability` |
| Site selection | `metro comparison site selection relocation HQ` |
| Policy risk | `political stability FEC regulatory notices` |
| Quantitative analysis | `econometric regression location scorecard underwriting` |

## Content / meta

| Task signal | Example query |
|-------------|---------------|
| Blog writing | `blog post writing structure style guide` |
| SEO review | `SEO optimization checklist meta description` |
| Create new skill | `create ADK skill definition SKILL.md` |
| Find any skill | `discover skills registry task capability` |

## Retail

| Task signal | Example query |
|-------------|---------------|
| Product search | `retail product search catalog inventory` |

## Search tips

1. Include **domain nouns** (FHIR, FRED, HUD, RxNorm) and **verbs** (evaluate, apply, resolve, compare).
2. Avoid ultra-short queries (`health`, `data`) — they match platform meta-skills.
3. If three rephrases fail, use `known-skills-catalog.md` for direct `load_skill`.
