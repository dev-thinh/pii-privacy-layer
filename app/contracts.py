"""Wire contracts. Request models are validated after strict UTF-8 JSON decoding."""

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

Kind = Literal[
    "PERSON",
    "EMAIL",
    "PHONE",
    "IP_ADDRESS",
    "CUSTOM",
    "SECRET",
    "BANK_ACCOUNT",
    "VN_TAX_ID",
    "VN_NATIONAL_ID",
    "MAC_ADDRESS",
    "CREDIT_CARD",
]
KINDS = get_args(Kind)
Action = Literal["mask", "redact", "keep"]


class Failure(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Detect(Strict):
    text: str = Field(min_length=1, examples=["Contact Alice at alice@example.com."])
    language: Literal["en", "vi", "auto"] = "en"

    @field_validator("text")
    @classmethod
    def nonblank(cls, text):
        if text.isspace():
            raise ValueError()
        return text


class Decision(Strict):
    entity_id: str = Field(examples=["e1"])
    action: Action = Field(examples=["redact"])


class Addition(Strict):
    start: int = Field(ge=0, examples=[0])
    end: int = Field(gt=0, examples=[5])
    type: Literal["CUSTOM"]
    action: Action = "mask"


class Versioned(Strict):
    version: int = Field(ge=1, examples=[1])


class Adjustment(Strict):
    entity_id: str
    span_index: int = Field(default=0, ge=0)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    type: Kind | None = None


class Patch(Versioned):
    adjust_spans: list[Adjustment] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    additional_entities: list[Addition] = Field(default_factory=list)


class Reference(Versioned):
    session_id: str = Field(min_length=1, examples=["sess_example"])


class Approval(Reference):
    approved: bool = Field(examples=[True])

    @field_validator("approved")
    @classmethod
    def confirm(cls, approved):
        if not approved:
            raise ValueError()
        return approved


class Reply(Reference):
    text: str = Field(examples=["Contact [EMAIL_1] for details."])


Source = Literal["structured", "ner", "list_context", "local_context", "manual", "repeat"]


class Suggestion(Strict):
    type: Literal["PERSON"] = "PERSON"
    start: int
    end: int
    score: float = Field(ge=0, le=1)
    source: Literal["ner"] = "ner"


class Group(Strict):
    source: Source = "manual"
    score: float | None = Field(default=None, ge=0, le=1)
    id: str
    type: Kind
    value: str
    placeholder: str
    action: Action
    allowed_actions: tuple[Action, ...]
    spans: tuple[tuple[int, int], ...]


class Review(Reference):
    suggestions: tuple[Suggestion, ...] = ()
    status: Literal["review"] = "review"
    expires_in: int = Field(ge=0)
    entities: tuple[Group, ...]
    preview: str


class Final(Reference):
    status: Literal["dehydrated"] = "dehydrated"
    text: str


class Restored(Strict):
    status: Literal["rehydrated"] = "rehydrated"
    text: str
