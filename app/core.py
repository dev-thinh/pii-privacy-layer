import re
from dataclasses import dataclass
from typing import Protocol

from .contracts import KINDS, Failure, Group, Kind, Patch

# Fixed alternatives and a single boundary check. Never search for a distant ']'.
OPENER = re.compile(r"\[(?:PERSON|IP|EMAIL|PHONE|CUSTOM|REDACTED)(?=[_\d\s\]]|\Z)", re.I)
REDACTED = "[REDACTED]"


def reject_reserved(text: str):
    if OPENER.search(text):
        raise Failure("INVALID_PLACEHOLDER")


def restore(text: str, mapping: dict[str, str], limit: int) -> str:
    pieces = []
    cursor = size = 0
    for match in OPENER.finditer(text):
        start = match.start()
        # Indices cannot have more digits than the configured span limit
        # (bounded to 32-bit in settings).
        end = text.find("]", start, start + 24)
        if end < 0:
            raise Failure("INVALID_PLACEHOLDER")
        token = text[start : end + 1]
        value = REDACTED if token == REDACTED else mapping.get(token)
        if value is None:
            raise Failure("INVALID_PLACEHOLDER")
        size += start - cursor + len(value)
        if size > limit:
            raise Failure("OUTPUT_TOO_LARGE")
        pieces.extend((text[cursor:start], value))
        cursor = end + 1
    if size + len(text) - cursor > limit:
        raise Failure("OUTPUT_TOO_LARGE")
    pieces.append(text[cursor:])
    return "".join(pieces)


@dataclass(frozen=True)
class Candidate:
    type: Kind
    start: int
    end: int


class Detector(Protocol):
    def detect(self, text: str, language: str) -> list[Candidate]: ...


def resolve(text, candidates):
    unique = set()
    for c in candidates:
        if (
            c.type not in KINDS
            or c.type == "CUSTOM"
            or type(c.start) is not int
            or type(c.end) is not int
            or not 0 <= c.start < c.end <= len(text)
        ):
            raise Failure("DETECTOR_UNAVAILABLE")
        unique.add(c)
    result = []
    for c in sorted(unique, key=lambda x: (x.start, -x.end, x.type == "PERSON")):
        if result and result[-1].end > c.start:
            previous = result[-1]
            if previous.type != "PERSON" and c.type == "PERSON" and previous.end >= c.end:
                continue
            raise Failure("DETECTOR_UNAVAILABLE")
        result.append(c)
    return result


@dataclass(frozen=True)
class Content:
    groups: tuple[Group, ...]
    preview: str


def render(text, groups):
    pieces = []
    cursor = 0
    occurrences = ((span, g) for g in groups for span in g.spans)
    for (start, end), group in sorted(occurrences, key=lambda item: item[0]):
        if start < cursor:
            raise Failure("INVALID_SPAN")
        replacement = {"keep": group.value, "mask": group.placeholder, "redact": REDACTED}
        pieces.extend((text[cursor:start], replacement[group.action]))
        cursor = end
    pieces.append(text[cursor:])
    return Content(tuple(groups), "".join(pieces))


@dataclass(frozen=True)
class Policy:
    keep: frozenset[str]
    max_spans: int

    def build(self, text, candidates):
        spans = resolve(text, candidates)
        if len(spans) > self.max_spans:
            raise Failure("INPUT_TOO_LARGE")
        return self._extend(text, [], ((c, "mask") for c in spans))

    def patch(self, text, content, patch: Patch):
        staged = {g.id: g for g in content.groups}
        seen = set()
        for decision in patch.decisions:
            key = decision.entity_id
            if key in seen or key not in staged:
                raise Failure("INVALID_INPUT")
            seen.add(key)
            if decision.action not in staged[key].allowed_actions:
                raise Failure("POLICY_DENIED")
            staged[key] = staged[key].model_copy(update={"action": decision.action})
        additions = sorted(patch.additional_entities, key=lambda a: a.start)
        return self._extend(
            text,
            staged.values(),
            ((Candidate("CUSTOM", a.start, a.end), a.action) for a in additions),
        )

    def _extend(self, text, existing, additions):
        groups = {(g.type, g.value): g for g in existing}
        counters = {kind: sum(g.type == kind for g in existing) for kind in KINDS}
        count = sum(len(g.spans) for g in existing)
        for c, action in additions:
            if not 0 <= c.start < c.end <= len(text):
                raise Failure("INVALID_SPAN")
            value = text[c.start : c.end]
            span = (c.start, c.end)
            key = c.type, value
            if key in groups:
                g = groups[key]
                if g.action != action:
                    raise Failure("INVALID_SPAN")
                if span in g.spans:
                    continue
                groups[key] = g.model_copy(update={"spans": tuple(sorted((*g.spans, span)))})
            else:
                allowed = ("mask", "redact", "keep") if c.type in self.keep else ("mask", "redact")
                if action not in allowed:
                    raise Failure("POLICY_DENIED")
                counters[c.type] += 1
                prefix = "IP" if c.type == "IP_ADDRESS" else c.type
                groups[key] = Group(
                    id=f"e{len(groups) + 1}",
                    type=c.type,
                    value=value,
                    placeholder=f"[{prefix}_{counters[c.type]}]",
                    action=action,
                    allowed_actions=allowed,
                    spans=(span,),
                )
            count += 1
            if count > self.max_spans:
                raise Failure("INPUT_TOO_LARGE")
        return render(text, groups.values())
