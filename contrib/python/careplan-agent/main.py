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

"""Agent Engine entrypoint.

The deployed reasoning engine is configured with entrypoint ``main:app``, so
this module name and the ``app`` symbol are part of the deployment contract —
renaming either requires redeploying with a matching ``entrypoint_module`` /
``entrypoint_object``.

The runtime registers its default operations by introspecting ``app`` for
``query``/``stream_query``. A bare ``google.adk.apps.App`` has neither and the
container fails its startup probe; ``AdkApp`` is the wrapper that projects an
ADK agent onto that interface.
"""

from vertexai.agent_engines import AdkApp

from app.agent import root_agent

app = AdkApp(agent=root_agent, enable_tracing=True)
