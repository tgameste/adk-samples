# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Agent Platform Skill Registry access.

The maternal domain playbooks the agents follow (terminology resolution,
guideline application, measure evaluation) live in the Skill Registry rather
than in this repo, so they can be revised without redeploying the agent.
"""

from __future__ import annotations

import logging
import os

import google.auth
from google.adk.integrations.skill_registry.gcp_skill_registry import (
    GCPSkillRegistry,
)
from google.adk.skills import Frontmatter, Skill, SkillRegistry
from google.adk.tools.skill_toolset import SkillToolset

logger = logging.getLogger(__name__)

# Skills these agents rely on by name. Listed here so a reader can see the
# dependency without grepping the instruction strings, and so the README and
# instructions cannot drift apart silently.
MATERNAL_SKILLS = (
    "maternal-detect-hypertension-risk",
    "maternal-guideline-evaluate",
    "maternal-guideline-apply",
    "maternal-activity-apply",
    "maternal-measure-evaluate",
    "rxnorm-term-resolver",
    "fda-drug-evidence",
    "skill-finder",
)


class _LazySkillRegistry(SkillRegistry):
    """Defers constructing GCPSkillRegistry's live client until first use.

    GCPSkillRegistry.__init__ eagerly opens a vertexai.Client, whose internals
    hold a non-picklable thread lock. Agent Engine deep-copies the whole agent
    tree during deploy-time validation (AdkApp.clone()), so a toolset holding a
    live client at construction time breaks deployment with "cannot pickle
    '_thread.lock' object". This wrapper stores only the picklable
    project/location strings and builds the real registry on first use, which
    happens well after any deploy-time clone.
    """

    def __init__(self, project_id: str, location: str) -> None:
        self._project_id = project_id
        self._location = location
        self._delegate: GCPSkillRegistry | None = None

    def _get_delegate(self) -> GCPSkillRegistry:
        if self._delegate is None:
            self._delegate = GCPSkillRegistry(
                project_id=self._project_id, location=self._location
            )
        return self._delegate

    async def get_skill(self, *, name: str) -> Skill:
        return await self._get_delegate().get_skill(name=name)

    async def search_skills(self, *, query: str) -> list[Frontmatter]:
        return await self._get_delegate().search_skills(query=query)

    def search_tool_description(self) -> str | None:
        # GCPSkillRegistry.search_tool_description() always returns None and
        # never touches the client, so this never needs the real delegate.
        return None

    def __deepcopy__(self, memo: dict) -> _LazySkillRegistry:
        return _LazySkillRegistry(self._project_id, self._location)


def build_skill_toolset() -> SkillToolset | None:
    """Expose search_skills, load_skill, and load_skill_resource.

    Returns None when no project is configured so the recipe still imports on
    a machine without cloud access; the agents then fall back to reasoning
    without the domain playbooks and say so.
    """

    try:
        _, project_id = google.auth.default()
    except Exception:
        logger.info("No default credentials; skill registry disabled.")
        return None

    if not project_id:
        return None

    try:
        registry = _LazySkillRegistry(
            project_id=project_id,
            location=os.environ.get("SKILL_REGISTRY_LOCATION", "us-central1"),
        )
        return SkillToolset(registry=registry)
    except Exception:
        logger.exception("Skill registry unavailable; continuing without it.")
        return None
