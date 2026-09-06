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

"""The recipe imports and builds its agent without cloud access."""

from __future__ import annotations


def test_root_agent_is_importable() -> None:
    from app.agent import root_agent

    assert root_agent is not None


def test_the_data_tool_is_wired_up() -> None:
    """Without this tool the agent can only answer from memory."""
    from app.agent import root_agent

    names = {getattr(tool, "name", "") for tool in root_agent.tools}
    assert "query_fhir_data" in names
