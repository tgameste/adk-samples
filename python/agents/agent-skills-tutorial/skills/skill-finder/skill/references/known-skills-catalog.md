# Known Skills Catalog (us-central1)

Use for **direct `load_skill`** when semantic search returns poor matches. IDs are kebab-case.

## Meta

| Skill ID | Purpose |
|----------|---------|
| `skill-finder` | Discover and select registry skills for a task |
| `skill-creator` | Generate new SKILL.md definitions |
| `gcp-skill-registry` | Platform skill-registry documentation |

## Content / blog

| Skill ID | Purpose |
|----------|---------|
| `blog-writer` | Blog structure and style |
| `content-research-writer` | Research methodology for posts |
| `seo-checklist` | SEO optimization checklist |

## Healthcare / maternal

| Skill ID | Purpose |
|----------|---------|
| `maternal-detect-hypertension-risk` | Pregnancy BP / preeclampsia risk |
| `maternal-measure-evaluate` | FHIR Measure $evaluate-measure |
| `maternal-guideline-apply` | Apply PlanDefinition guidelines |
| `maternal-guideline-evaluate` | Evaluate CQL Library artifacts |
| `maternal-activity-apply` | Apply ActivityDefinition $apply |
| `fda-drug-evidence` | openFDA drug regulatory evidence |
| `rxnorm-term-resolver` | Medication → RxNorm concept |

## Economic research

| Skill ID | Purpose |
|----------|---------|
| `economic-macro-hub` | FRED, BEA, Census, tax data |
| `economic-labor-matrix` | BLS, talent, AI workforce exposure |
| `economic-housing-infrastructure` | HUD, EIA, MLS, climate |
| `economic-policy-volatility` | FEC, regulatory, lobbying |
| `economic-quantitative-synthesis` | Econometrics, scorecard, underwriting |
| `economic-site-selection` | Metro matrix / HQ relocation |

## Retail

| Skill ID | Purpose |
|----------|---------|
| `retail-product-search` | Product catalog search |

## Stale / avoid

| Skill ID | Note |
|----------|------|
| `rx-norm` | Deprecated duplicate — use `rxnorm-term-resolver` |

Refresh this catalog after registering new skills with `scripts/register_skills.py`.
