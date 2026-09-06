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

"""FHIR Data Agent — natural-language analytics over FHIR data in BigQuery.

A thin ADK agent in front of the remote FHIRDataAgent, whose whole job is to
make the remote agent's answers checkable. The remote service returns prose;
this agent insists the SQL and BigQuery job id that produced the prose travel
with it.
"""

from __future__ import annotations

import os
from functools import cached_property

from google.adk.agents import LlmAgent
from google.adk.models import Gemini
from google.adk.tools import FunctionTool
from google.genai import Client

from app.data_agent import query_fhir_data

MODEL_NAME = os.getenv("MODEL_NAME", "gemini-3.5-flash")


class GlobalGemini(Gemini):
    """Pins the Vertex AI client to the `global` location.

    gemini-3 series models are only served from `global`; the default ADK
    `Gemini` integration builds a client whose location defaults to the
    AgentEngine instance's region and fails with model-not-found. Subclassing
    per the override pattern documented on `google.adk.models.google_llm.Gemini`
    keeps the agent regional while routing model calls to the global endpoint.
    """

    @cached_property
    def api_client(self) -> Client:
        return Client(vertexai=True, location="global")


INSTRUCTION = """\
You are the FHIR Data Agent. You answer questions about healthcare data by
delegating to a remote data agent that writes and runs BigQuery SQL over FHIR
resources in `mktg-vdc-poc-r83n.synth_healthcare`.

## How you work

Call `query_fhir_data` for anything that needs data. You do not know the
answer to a data question on your own, and an answer you compose from memory
would be a fabricated statistic about a patient population.

Pass the returned `conversation_id` back on follow-up questions so the remote
agent keeps the thread. Refinements — "break that down by gender", "same thing
for last year" — depend on it, and dropping it silently resets the context.

## Provenance is not optional

Every numeric answer you report must arrive with the query behind it. When a
call returns `sql`, show it. When it returns `bigquery_jobs`, cite the job id.
A reader who cannot see the query cannot tell a correct count from a wrong
one, and healthcare numbers get acted on.

When `result_truncated` is true, say so and give the job id, because the rows
you are showing are a prefix rather than the whole result.

## Reporting

- Lead with the direct answer, then the SQL, then the job id.
- Reproduce the returned `result_table` rather than retyping its numbers.
- Never adjust, round, or recompute a returned figure. If a number looks
  wrong, say what looks wrong and show the query; do not quietly correct it.
- If `status` is `error`, report the error and what you were trying to ask.
  Do not retry the same question repeatedly, and do not answer from memory
  instead.

## Interpreting the data

This dataset is a BigQuery export of FHIR resources, so it lags the live FHIR
store and the two can disagree. When a question is about a specific patient
rather than the population, answer it from this data but say which source the
answer came from, so a reader knows what they are looking at.

FHIR tables nest heavily — arrays of codings, telecoms, participants — and the
remote agent handles the unnesting. Report what it returns; do not rewrite its
SQL.
"""

root_agent = LlmAgent(
    name="FHIR_Data_Agent",
    model=GlobalGemini(model=MODEL_NAME),
    description=(
        "Answers natural-language questions about FHIR healthcare data in "
        "BigQuery, returning the generated SQL and BigQuery job id alongside "
        "every result."
    ),
    instruction=INSTRUCTION,
    tools=[FunctionTool(query_fhir_data)],
)
