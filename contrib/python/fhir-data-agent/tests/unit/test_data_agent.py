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

"""Tests for the remote FHIRDataAgent client.

The wire format here is a Google variant of A2A that is not covered by the
published spec, so it was derived by probing the live endpoint. RECORDED_STREAM
is a real (trimmed) response, which is what makes these tests worth anything:
if the remote format shifts, the parser breaks here rather than in production.

Nothing in this file reaches the network.
"""

from __future__ import annotations

import pytest

from app import data_agent

CONTEXT = "projects/p/locations/us/conversations/102ff529"
JOB_ID = "job_Hp4AqYYy5SUOwFTg4G8iPzpI5BCI"
SQL = (
    "SELECT COUNT(*) AS patient_record_count\n"
    "FROM `mktg-vdc-poc-r83n.synth_healthcare.Patient`"
)


def _gda(subtype: str, **extra: object) -> dict:
    return {"metadata": {"gda_message": {"subType": subtype, **extra}}}


RECORDED_STREAM: list[dict] = [
    {"task": {"id": "70aab0c7", "contextId": CONTEXT, "status": {}}},
    {
        "statusUpdate": {
            "status": {
                "state": "TASK_STATE_WORKING",
                "message": {
                    "content": [
                        {"text": "Running a query", **_gda("thought")},
                    ]
                },
            }
        }
    },
    {
        "artifactUpdate": {
            "artifact": {
                "name": "Final response",
                "parts": [
                    {
                        "text": "\nThere are 10 Patient records in the dataset.",
                        **_gda("final_response"),
                    }
                ],
            }
        }
    },
    {
        "artifactUpdate": {
            "artifact": {
                "name": "Generated SQL",
                "parts": [{"text": "", **_gda("generated_sql", value=SQL)}],
            }
        }
    },
    {
        "artifactUpdate": {
            "artifact": {
                "name": "BigQuery job",
                "parts": [
                    {
                        "data": {
                            "data": {
                                "projectId": "mktg-vdc-poc-r83n",
                                "jobId": JOB_ID,
                                "location": "US",
                            }
                        },
                        **_gda("big_query_job"),
                    },
                    # Scratch destination table: no jobId, not worth surfacing.
                    {
                        "data": {
                            "data": {
                                "datasetId": "_06a05718",
                                "tableId": "anon",
                            }
                        },
                        **_gda("big_query_job"),
                    },
                ],
            }
        }
    },
    {
        "artifactUpdate": {
            "artifact": {
                "name": "Data result",
                "parts": [
                    {
                        "text": "| patient_record_count |\n| :--- |\n| 10.0 |",
                        **_gda("result_data"),
                    }
                ],
            }
        }
    },
    {
        "statusUpdate": {
            "status": {
                "state": "TASK_STATE_WORKING",
                "message": {
                    "content": [
                        {
                            "data": {
                                "data": {
                                    "recommendedQuestionsResponse": {
                                        "questions": ["Break down by gender."]
                                    }
                                }
                            }
                        }
                    ]
                },
            }
        }
    },
    {
        "statusUpdate": {
            "status": {"state": "TASK_STATE_COMPLETED"},
            "final": True,
        }
    },
]


class TestStreamParsing:
    """The answer, its SQL, and its job id have to survive together."""

    @pytest.fixture
    def parsed(self) -> dict:
        return data_agent.parse_stream(RECORDED_STREAM)

    def test_reports_success(self, parsed: dict) -> None:
        assert parsed["status"] == "ok"

    def test_extracts_the_answer(self, parsed: dict) -> None:
        assert (
            parsed["answer"] == "There are 10 Patient records in the dataset."
        )

    def test_extracts_the_sql(self, parsed: dict) -> None:
        """SQL arrives in metadata `value`, not in the part text."""
        assert parsed["sql"] == [SQL]

    def test_extracts_the_bigquery_job(self, parsed: dict) -> None:
        assert [j["jobId"] for j in parsed["bigquery_jobs"]] == [JOB_ID]

    def test_ignores_the_scratch_destination_table(self, parsed: dict) -> None:
        """A part with no jobId is the anonymous result table, not a job."""
        assert all("jobId" in job for job in parsed["bigquery_jobs"])

    def test_extracts_the_result_table(self, parsed: dict) -> None:
        assert "patient_record_count" in parsed["result_table"]
        assert parsed["result_truncated"] is False

    def test_carries_the_conversation_id_for_followups(
        self, parsed: dict
    ) -> None:
        assert parsed["conversation_id"] == CONTEXT

    def test_collects_thoughts_and_suggestions(self, parsed: dict) -> None:
        assert "Running a query" in parsed["thoughts"]
        assert parsed["suggested_followups"] == ["Break down by gender."]

    def test_a_failed_task_is_reported_as_an_error(self) -> None:
        events = [{"statusUpdate": {"status": {"state": "TASK_STATE_FAILED"}}}]
        assert data_agent.parse_stream(events)["status"] == "error"

    def test_an_empty_stream_does_not_crash(self) -> None:
        """A silent remote agent must not look like a successful answer."""
        parsed = data_agent.parse_stream([])
        assert parsed["answer"] == ""
        assert parsed["sql"] == []

    def test_large_tables_are_truncated_and_flagged(self) -> None:
        big = "x" * (data_agent._MAX_TABLE_CHARS + 500)
        events = [
            {
                "artifactUpdate": {
                    "artifact": {
                        "parts": [{"text": big, **_gda("result_data")}]
                    }
                }
            }
        ]
        parsed = data_agent.parse_stream(events)
        assert parsed["result_truncated"] is True
        assert len(parsed["result_table"]) == data_agent._MAX_TABLE_CHARS


class TestEndpointValidation:
    """The endpoint is configuration-controlled, so it is constrained."""

    def test_defaults_to_the_conversational_analytics_agent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FHIR_DATA_AGENT_URL", raising=False)
        assert data_agent.agent_endpoint() == data_agent.DEFAULT_AGENT_URL

    @pytest.mark.parametrize(
        "url",
        [
            "http://geminidataanalytics.us.rep.googleapis.com/v1beta",
            "https://attacker.example.com/v1beta",
            "https://googleapis.com.attacker.example/v1beta",
        ],
    )
    def test_rejects_non_google_https_endpoints(
        self, monkeypatch: pytest.MonkeyPatch, url: str
    ) -> None:
        monkeypatch.setenv("FHIR_DATA_AGENT_URL", url)
        with pytest.raises(ValueError):
            data_agent.agent_endpoint()

    def test_strips_a_trailing_slash(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The path is joined with `/v1/message:stream`, so this would 404."""
        monkeypatch.setenv("FHIR_DATA_AGENT_URL", "https://x.googleapis.com/a/")
        assert data_agent.agent_endpoint() == "https://x.googleapis.com/a"


class TestQueryGuards:
    def test_an_empty_question_never_reaches_the_network(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def explode(*args: object, **kwargs: object) -> None:
            raise AssertionError("should not have called the remote agent")

        monkeypatch.setattr(data_agent.requests, "post", explode)
        assert data_agent.query_fhir_data("   ")["status"] == "error"
