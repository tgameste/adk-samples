"""Clinical document generation from a windowed patient record.

The pipeline is document-agnostic: a `DocumentSpec` names the sections, the
content contract for each one, and the template that composes them. ISBAR
shift endorsement is one spec; the maternal risk-change documents are others.
"""

import concurrent.futures
import pathlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import yaml
from google import genai
from google.genai import types

yaml.add_representer(
    data_type=type(None),
    representer=lambda self, _: self.represent_scalar(
        "tag:yaml.org,2002:null", ""
    ),
)

PATTERN = r"(\d{2}/\d{2}/\d{4})\^(\d{2}:\d{2}:\d{2})\^(.*)\^(.*)\^(.*)"
MEDICAL_ORDERS_TEXT = "MEDICATION ORDERS"
MED_ORDER_PATTERN = r"(.+)-(.+)-(.*)-(\d+) Day\(s\)-([^-]*)-(\d{2}/\d{2}/\d{4})"

CONFIG_DIR = pathlib.Path(__file__).parent / "configs"
MATERNAL_DIR = CONFIG_DIR / "maternal"

ISBAR_YAML = CONFIG_DIR / "isbar_config.yaml"
SITUATION_TEMPLATE = CONFIG_DIR / "situation_template.txt"
ASSESSMENT_TEMPLATE = CONFIG_DIR / "assessment_template.txt"
ID_AND_BACKGROUND_TEMPLATE = CONFIG_DIR / "id_and_background_template.txt"
RECO_AND_TRANSFER_TEMPLATE = CONFIG_DIR / "reco_and_transfer_template.txt"
ISBAR_TEMPLATE = CONFIG_DIR / "isbar_template.txt"

MATERNAL_YAML = MATERNAL_DIR / "maternal_config.yaml"

# Each document declares its own system instruction. The audiences differ too
# much to share one: a shift endorsement is written for the next nurse on an
# inpatient ward, while the patient letter is addressed to the patient herself
# and must avoid the clinical register entirely.

ISBAR_SYSTEM_INSTRUCTION = """You are an expert in medical journaling and have in depth experience in creating medical documentation of patients admitted at your hospital. You will be given medical notes entered by doctors and nurses in the hospital management software. You always create accurate documentation based on the facts and information provided to you and never miss capturing any critical information"""

OB_SYSTEM_INSTRUCTION = """You are an experienced obstetric clinician writing follow-up documentation for another clinician who will take over the patient's care. You are concise and factual. You report every finding alongside the date it was recorded, you distinguish what the record demonstrates from what has been inferred from it, and you say plainly when data is missing rather than filling the gap. You never assert a finding that the supplied record does not contain."""

PATIENT_SYSTEM_INSTRUCTION = """You are a midwife writing directly to a pregnant patient in her own language. You explain what is happening and what she needs to do in short, everyday sentences she can act on without help from anyone else. Your tone is warm, calm and respectful, never alarming. You never use clinical jargon, risk scores, abbreviations or record identifiers. You never state or imply a diagnosis, a prognosis, or how likely harm is. You never introduce a fact that the supplied information does not contain."""


@dataclass(frozen=True)
class SectionSpec:
    """One independently generated section of a document.

    Attributes:
        name: Key the rendered section is exposed under to the composition
            template.
        template: Prompt template for the section.
        config_keys: Keys read from the document's YAML content contract, in
            the order the template interpolates them.
        inputs: Context fields the template interpolates before the config
            keys, in template order.
    """

    name: str
    template: pathlib.Path
    config_keys: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocumentSpec:
    """A document: its sections, content contract, and composition template.

    Attributes:
        name: Identifier used in error messages.
        config: YAML content contract for the document's sections.
        composition_template: Prompt that assembles the rendered sections.
        sections: Sections generated independently, in document order.
        system_instruction: Voice and audience for every call this document
            makes, covering both the section and composition passes.
    """

    name: str
    config: pathlib.Path
    composition_template: pathlib.Path
    sections: tuple[SectionSpec, ...]
    system_instruction: str


ISBAR_SPEC = DocumentSpec(
    name="isbar_shift_endorsement",
    config=ISBAR_YAML,
    composition_template=ISBAR_TEMPLATE,
    system_instruction=ISBAR_SYSTEM_INSTRUCTION,
    sections=(
        SectionSpec(
            name="id_and_background_text",
            template=ID_AND_BACKGROUND_TEMPLATE,
            config_keys=("identification", "background"),
            inputs=("background_document",),
        ),
        SectionSpec(
            name="situation_text",
            template=SITUATION_TEMPLATE,
            config_keys=("situation",),
            inputs=("time_bound_document", "med_orders"),
        ),
        SectionSpec(
            name="assessment_text",
            template=ASSESSMENT_TEMPLATE,
            config_keys=("assessment",),
            inputs=("time_bound_document",),
        ),
        SectionSpec(
            name="reco_and_transfer_text",
            template=RECO_AND_TRANSFER_TEMPLATE,
            config_keys=("recommendation", "patient_transfer"),
            inputs=("time_bound_document",),
        ),
    ),
)


def _maternal_section(
    name: str, filename: str, *config_keys: str
) -> SectionSpec:
    """Maternal sections all read the same prepared narrative."""

    return SectionSpec(
        name=name,
        template=MATERNAL_DIR / filename,
        config_keys=config_keys,
        inputs=("time_bound_document",),
    )


OB_HANDOFF_SPEC = DocumentSpec(
    name="maternal_ob_followup",
    config=MATERNAL_YAML,
    composition_template=MATERNAL_DIR / "ob_document_template.txt",
    system_instruction=OB_SYSTEM_INSTRUCTION,
    sections=(
        _maternal_section(
            "classification_text",
            "ob_classification_template.txt",
            "ob_classification",
        ),
        _maternal_section("basis_text", "ob_basis_template.txt", "ob_basis"),
        _maternal_section("plan_text", "ob_plan_template.txt", "ob_plan"),
        _maternal_section("gaps_text", "ob_gaps_template.txt", "ob_gaps"),
    ),
)

PATIENT_LETTER_SPEC = DocumentSpec(
    name="maternal_patient_instructions",
    config=MATERNAL_YAML,
    composition_template=MATERNAL_DIR / "patient_document_template.txt",
    system_instruction=PATIENT_SYSTEM_INSTRUCTION,
    sections=(
        _maternal_section(
            "whats_changed_text",
            "patient_whats_changed_template.txt",
            "patient_whats_changed",
        ),
        _maternal_section(
            "actions_text",
            "patient_actions_template.txt",
            "patient_actions",
        ),
        _maternal_section(
            "warning_signs_text",
            "patient_warning_signs_template.txt",
            "patient_warning_signs",
        ),
    ),
)


# Clinical records legitimately describe violence, self-harm and sexual
# history. Blocking on those categories would silently drop the very findings
# a handover exists to communicate.
SAFETY_SETTINGS = [
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=types.HarmBlockThreshold.BLOCK_NONE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=types.HarmBlockThreshold.BLOCK_NONE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=types.HarmBlockThreshold.BLOCK_NONE,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=types.HarmBlockThreshold.BLOCK_NONE,
    ),
]


def generation_config(
    system_instruction: str,
) -> types.GenerateContentConfig:
    """Build the generation config for one document's audience."""

    return types.GenerateContentConfig(
        temperature=0,
        top_p=0.95,
        candidate_count=1,
        system_instruction=system_instruction,
        safety_settings=SAFETY_SETTINGS,
    )


# google-adk 1.38+ turns a 429 from the model into a hard error rather than
# letting the client ride it out, so a request that used to be retried now
# aborts the whole turn. Section prompts below are dispatched concurrently,
# which is precisely where the per-project quota gets hit, so a bare client
# fails a whole document because one of its sections was throttled.
RETRY_OPTIONS = types.HttpRetryOptions(
    attempts=6,
    initial_delay=2.0,
    max_delay=60.0,
    exp_base=2.0,
    jitter=1.0,
    http_status_codes=[429, 500, 502, 503, 504],
)


def default_client() -> genai.Client:
    """A genai client that survives a transient quota blip."""

    return genai.Client(
        http_options=types.HttpOptions(retry_options=RETRY_OPTIONS)
    )


class Summarizer:
    """Generates a multi-section clinical document from a patient record."""

    def __init__(
        self,
        section_model: str,
        summary_model: str,
        client: genai.Client | None = None,
        spec: DocumentSpec = ISBAR_SPEC,
    ):
        self.client = client or default_client()
        self.section_model = section_model
        self.summary_model = summary_model
        self.generation_config = generation_config(spec.system_instruction)
        self.spec = spec

        with open(spec.config) as file:
            contract = yaml.safe_load(file) or {}

        # Each section prompt is prepared in two stages. The content contract
        # is baked in here, while the placeholders for the clinical text are
        # preserved as literal `{}` and filled per call.
        self.section_prompts = {
            section.name: section.template.read_text().format(
                *(["{}"] * len(section.inputs)),
                *(
                    yaml.dump(contract[key], indent=2)
                    for key in section.config_keys
                ),
            )
            for section in spec.sections
        }
        self.composition_prompt = spec.composition_template.read_text()

    def _find_nearest_timestamp(
        self,
        data: dict[datetime, str],
        target_datetime: datetime,
    ) -> datetime | None:
        """
        Finds the key in a dictionary with datetime objects as keys that is
        closest to a given target datetime.

        Args:
          data: A dictionary with datetime objects as keys.
          target_datetime: The target datetime object.

        Returns:
          The datetime object from the dictionary's keys that is closest to
          the target_datetime, or None if the dictionary is empty.
        """

        if not data:
            return None  # Handle empty dictionary case

        # Calculate time differences and store in a list of tuples (datetime, difference)
        time_diffs = [(dt, abs(dt - target_datetime)) for dt in data.keys()]

        # Sort by time difference
        time_diffs.sort(key=lambda item: item[1])

        # Return the datetime object with the smallest difference
        return time_diffs[0][0]

    def _extract_log_times(self) -> dict[datetime, str]:
        dt_dict = {}
        matches = re.finditer(PATTERN, self.document)
        for match in matches:
            date = match.group(1)
            time = match.group(2)
            start_pos = match.start()
            end_pos = match.end()
            datetime_str = f"{date} {time}"
            datetime_object = datetime.strptime(
                datetime_str, "%d/%m/%Y %H:%M:%S"
            )
            dt_dict[datetime_object] = self.document[start_pos:end_pos]
        return dt_dict

    def _extract_med_orders(self) -> list[dict[str, str]]:
        split_texts = self.document.split(MEDICAL_ORDERS_TEXT)
        med_text = split_texts[1].strip()
        med_text_lines = med_text.split("\n")
        # med_text_lines

        med_order_data = []
        for line in med_text_lines:
            match = re.match(MED_ORDER_PATTERN, line)
            if match:
                # print(match.groups())
                # fields = re.split(pattern, line)
                order = {
                    "Drug/Generic Item": match.group(1).strip(),
                    "Frequency": match.group(2).strip(),
                    "Instructions/Notes": match.group(3).strip(),
                    "Duration": match.group(4).strip(),
                    "OrderedBy": match.group(5).strip(),
                    "OrderedDate": match.group(6).strip(),
                }
                med_order_data.append(order)
        return med_order_data

    def _filter_by_order_date(
        self,
        data: list[dict[str, str]],
        target_date: str,
    ) -> list[dict[str, str]]:
        """
        Filters a list of dictionaries based on the 'OrderedDate' key,
        returning items with OrderedDate less than or equal to the target_date.

        Args:
            data: A list of dictionaries, where each dictionary represents an item
                with an 'OrderedDate' key.
            target_date: The date to filter by, in the format 'DD/MM/YYYY'.

        Returns:
            A new list containing only the dictionaries where 'OrderedDate' is
            less than or equal to the target_date.
        """
        filtered_data = []
        target_date_dt = datetime.strptime(target_date, "%Y-%m-%d")
        order_start_dt = target_date_dt - timedelta(days=2)
        for item in data:
            # Convert dates to datetime objects for comparison
            item_date = datetime.strptime(item["OrderedDate"], "%d/%m/%Y")
            if item_date <= target_date_dt and item_date >= order_start_dt:
                filtered_data.append(item)
        return filtered_data

    def _get_context(
        self,
        dt_dict: dict[datetime, str],
        start_dt: datetime,
        end_dt: datetime,
    ) -> str:
        nn_start = self._find_nearest_timestamp(dt_dict, start_dt)
        assert nn_start, "Start time not found in log times"

        nn_end = self._find_nearest_timestamp(dt_dict, end_dt)
        assert nn_end, "End time not found in log times"

        start_time_string = dt_dict[nn_start]
        end_time_string = dt_dict[nn_end]
        context_data = (
            self.document.split(start_time_string)[1]
            .split(end_time_string)[0]
            .strip()
        )
        return context_data

    def generate(
        self,
        file_path: pathlib.Path,
        start_time: datetime,
        end_time: datetime,
    ) -> types.GenerateContentResponse:
        """Summarizes a shift from a flat medical notes file.

        Args:
            file_path: The path to the file containing the medical notes & questionnaire.
            start_time: The start time of the shift.
            end_time: The end time of the shift.

        Returns:
            genai.types.GenerateContentResponse: A response object containing the shift summary.
        """

        with open(file_path) as txt_file:
            self.document = txt_file.read()

        with concurrent.futures.ThreadPoolExecutor() as executor:
            log_times_future = executor.submit(self._extract_log_times)
            med_orders_future = executor.submit(self._extract_med_orders)

            log_times = log_times_future.result()
            med_orders = med_orders_future.result()

        time_bound_document = self._get_context(log_times, start_time, end_time)
        end_date = str(end_time.date())

        time_bound_med_orders = self._filter_by_order_date(med_orders, end_date)

        return self.summarize(
            background_document=self.document,
            time_bound_document=time_bound_document,
            med_orders=time_bound_med_orders,
            start_time=start_time,
            end_time=end_time,
        )

    def summarize(
        self,
        background_document: str,
        time_bound_document: str,
        med_orders: list[dict[str, str]],
        start_time: datetime,
        end_time: datetime,
    ) -> types.GenerateContentResponse:
        """Runs the ISBAR pipeline over already time-bounded clinical text.

        Callers that source data from a system with native time filtering
        (such as FHIR) supply the window directly instead of relying on the
        flat-file regex slicing in `generate`.

        Args:
            background_document: Full record used for identification and background.
            time_bound_document: Clinical notes limited to the shift window.
            med_orders: Medication orders active during the shift.
            start_time: The start time of the shift.
            end_time: The end time of the shift.

        Returns:
            genai.types.GenerateContentResponse: A response object containing the shift summary.
        """

        med_order_text = (
            med_orders
            if med_orders
            else "No medication orders are recorded for this period."
        )

        return self.render(
            inputs={
                "background_document": background_document,
                "time_bound_document": time_bound_document,
                "med_orders": med_order_text,
            },
            composition_fields={
                "start_time": start_time,
                "end_time": end_time,
            },
        )

    def render(
        self,
        inputs: dict[str, Any],
        composition_fields: dict[str, Any] | None = None,
    ) -> types.GenerateContentResponse:
        """Generate every section in parallel, then compose the document.

        Args:
            inputs: Clinical text keyed by the input names the spec's sections
                declare.
            composition_fields: Extra named values the composition template
                interpolates alongside the rendered sections.

        Returns:
            genai.types.GenerateContentResponse: The composed document.
        """

        missing = {
            name
            for section in self.spec.sections
            for name in section.inputs
            if name not in inputs
        }
        if missing:
            raise KeyError(
                f"{self.spec.name} requires inputs {sorted(missing)}"
            )

        prompts = [
            self.section_prompts[section.name].format(
                *(inputs[name] for name in section.inputs)
            )
            for section in self.spec.sections
        ]

        with concurrent.futures.ThreadPoolExecutor() as executor:
            responses = tuple(
                executor.map(
                    lambda prompt: self.client.models.generate_content(
                        model=self.section_model,
                        contents=prompt,
                        config=self.generation_config,
                    ),
                    prompts,
                )
            )

        sections = {
            section.name: response.text or ""
            for section, response in zip(
                self.spec.sections, responses, strict=True
            )
        }

        return self.client.models.generate_content(
            model=self.summary_model,
            contents=self.composition_prompt.format(
                **sections, **(composition_fields or {})
            ),
            config=self.generation_config,
        )
