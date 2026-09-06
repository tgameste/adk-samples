"""Offline checks that every document spec is internally consistent."""

import string
import types
from datetime import datetime

import pytest
import yaml
from google.genai import types as genai_types
from nurse_handover import summary

SPECS = [
    summary.ISBAR_SPEC,
    summary.OB_HANDOFF_SPEC,
    summary.PATIENT_LETTER_SPEC,
]


def _positional_placeholders(text: str) -> int:
    return sum(
        1 for _, name, _, _ in string.Formatter().parse(text) if name == ""
    )


def _named_placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.name)
def test_spec_files_exist(spec: summary.DocumentSpec) -> None:
    assert spec.config.is_file()
    assert spec.composition_template.is_file()
    for section in spec.sections:
        assert section.template.is_file(), section.name


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.name)
def test_section_templates_match_their_declared_slots(
    spec: summary.DocumentSpec,
) -> None:
    """A template's placeholder count must equal inputs plus config keys.

    The prompts are built in two stages, so a mismatch here silently
    misaligns the content contract with the clinical text.
    """

    for section in spec.sections:
        expected = len(section.inputs) + len(section.config_keys)
        actual = _positional_placeholders(section.template.read_text())
        assert actual == expected, (
            f"{spec.name}/{section.name}: template has {actual} "
            f"placeholders, spec declares {expected}"
        )


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.name)
def test_config_keys_are_present_in_the_contract(
    spec: summary.DocumentSpec,
) -> None:
    contract = yaml.safe_load(spec.config.read_text())

    for section in spec.sections:
        for key in section.config_keys:
            assert key in contract, f"{spec.name}: missing '{key}'"
            assert contract[key], f"{spec.name}: '{key}' is empty"


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.name)
def test_composition_template_consumes_every_section(
    spec: summary.DocumentSpec,
) -> None:
    placeholders = _named_placeholders(spec.composition_template.read_text())

    for section in spec.sections:
        assert section.name in placeholders, (
            f"{spec.name}: composition template never uses '{section.name}'"
        )


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.name)
def test_prompts_build_without_a_model_client(
    spec: summary.DocumentSpec,
) -> None:
    summarizer = summary.Summarizer(
        section_model="stub",
        summary_model="stub",
        client=object(),
        spec=spec,
    )

    assert set(summarizer.section_prompts) == {
        section.name for section in spec.sections
    }
    for section in spec.sections:
        prompt = summarizer.section_prompts[section.name]
        # The content contract is baked in, and exactly the input slots
        # remain for the per-call clinical text.
        assert _positional_placeholders(prompt) == len(section.inputs)


def test_patient_letter_never_receives_the_full_clinical_narrative() -> None:
    """The patient spec must read the redacted narrative, like the OB spec.

    Both specs name the same input, so the caller is responsible for passing
    the correct narrative. This test pins the contract that makes that
    caller-side choice the only place redaction can be got wrong.
    """

    inputs = {
        section.name: section.inputs
        for section in summary.PATIENT_LETTER_SPEC.sections
    }

    assert all(names == ("time_bound_document",) for names in inputs.values())


class _RecordingModels:
    """Captures prompts instead of calling a model."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.configs: list[genai_types.GenerateContentConfig] = []

    def generate_content(
        self,
        model: str,
        contents: str,
        config: genai_types.GenerateContentConfig,
    ) -> types.SimpleNamespace:
        self.prompts.append(contents)
        self.configs.append(config)
        return types.SimpleNamespace(text=f"<generated from {model}>")


class _RecordingClient:
    def __init__(self) -> None:
        self.models = _RecordingModels()


def test_summarize_still_drives_the_isbar_pipeline() -> None:
    """The DocumentSpec refactor must not change the ISBAR call shape."""

    client = _RecordingClient()
    summarizer = summary.Summarizer(
        section_model="section-model",
        summary_model="summary-model",
        client=client,
        spec=summary.ISBAR_SPEC,
    )

    result = summarizer.summarize(
        background_document="BACKGROUND TEXT",
        time_bound_document="SHIFT TEXT",
        med_orders=[],
        start_time=datetime(2026, 8, 21, 7, 0),
        end_time=datetime(2026, 8, 21, 15, 0),
    )

    # Four sections plus one composition call.
    assert len(client.models.prompts) == 5
    section_prompts = client.models.prompts[:4]
    composition = client.models.prompts[4]

    assert any("BACKGROUND TEXT" in prompt for prompt in section_prompts)
    assert sum("SHIFT TEXT" in prompt for prompt in section_prompts) == 3
    assert "No medication orders are recorded" in " ".join(section_prompts)
    assert "<generated from section-model>" in composition
    assert "2026-08-21 07:00:00" in composition
    assert result.text == "<generated from summary-model>"


def test_render_rejects_a_missing_input_instead_of_formatting_blindly() -> None:
    summarizer = summary.Summarizer(
        section_model="stub",
        summary_model="stub",
        client=_RecordingClient(),
        spec=summary.OB_HANDOFF_SPEC,
    )

    with pytest.raises(KeyError, match="time_bound_document"):
        summarizer.render(inputs={})


def test_isbar_spec_is_unchanged_by_the_refactor() -> None:
    names = [section.name for section in summary.ISBAR_SPEC.sections]

    assert names == [
        "id_and_background_text",
        "situation_text",
        "assessment_text",
        "reco_and_transfer_text",
    ]


def test_every_spec_declares_its_own_audience() -> None:
    """No two documents may share a system instruction.

    The three audiences are a ward nurse, an obstetrician and the patient
    herself. Sharing one instruction is what previously cast the patient
    letter as inpatient hospital documentation.
    """

    instructions = [spec.system_instruction for spec in SPECS]

    assert all(instruction.strip() for instruction in instructions)
    assert len(set(instructions)) == len(SPECS)


@pytest.mark.parametrize(
    "spec",
    [summary.OB_HANDOFF_SPEC, summary.PATIENT_LETTER_SPEC],
    ids=lambda spec: spec.name,
)
def test_maternal_specs_drop_the_inpatient_framing(
    spec: summary.DocumentSpec,
) -> None:
    """Maternal documents are outpatient prenatal, not ward handover."""

    instruction = spec.system_instruction.lower()

    assert "admitted at your hospital" not in instruction
    assert "hospital management software" not in instruction


def test_patient_instruction_states_the_disclosure_limits() -> None:
    instruction = summary.PATIENT_SYSTEM_INSTRUCTION.lower()

    assert "diagnosis" in instruction
    assert "jargon" in instruction


def test_isbar_instruction_is_preserved_verbatim() -> None:
    """Shift endorsement behaviour must not shift underneath the refactor."""

    assert summary.ISBAR_SPEC.system_instruction == (
        summary.ISBAR_SYSTEM_INSTRUCTION
    )
    assert "medical journaling" in summary.ISBAR_SYSTEM_INSTRUCTION


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.name)
def test_system_instruction_reaches_every_model_call(
    spec: summary.DocumentSpec,
) -> None:
    """Section and composition passes must share the document's voice.

    The composition call can reintroduce vocabulary the sections avoided, so
    it needs the same instruction rather than a default.
    """

    client = _RecordingClient()
    summarizer = summary.Summarizer(
        section_model="section-model",
        summary_model="summary-model",
        client=client,
        spec=spec,
    )

    inputs = {
        name: f"<{name}>"
        for section in spec.sections
        for name in section.inputs
    }
    _ = summarizer.render(inputs=inputs, composition_fields=_stub_fields(spec))

    assert len(client.models.configs) == len(spec.sections) + 1
    for config in client.models.configs:
        assert config.system_instruction == spec.system_instruction
        assert config.temperature == 0


def _stub_fields(spec: summary.DocumentSpec) -> dict[str, str]:
    """Placeholder values for whatever the composition template names."""

    section_names = {section.name for section in spec.sections}
    return {
        name: f"<{name}>"
        for name in _named_placeholders(spec.composition_template.read_text())
        if name not in section_names
    }
