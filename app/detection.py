"""Local inference only. No model discovery, download or DNS lookup."""

import ipaddress
import re
import unicodedata
from threading import Lock

import phonenumbers

from .core import Candidate, resolve
from .names import repeated_names
from .sensitive import sensitive

EMAIL = re.compile(
    r"(?<![\w.+%@-])([a-zA-Z0-9_%+.-][a-zA-Z0-9_%+.'-]{0,63})@([a-zA-Z0-9.-]{1,254})(?![\w@.-])"
)
LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
# Only an unambiguous, non-hexadecimal field label can consume a colon.
# Otherwise keep the entire address candidate for IPv6 validation.
ADDRESS = re.compile(
    r"(?<![\w.:])(?:[a-fA-F0-9]*+[g-zG-Z_]\w*+:)?(?P<literal>[a-fA-F0-9:.]++)(?!\w)"
)


V4 = re.compile(
    r"(?<![\w.:])(?:[\w.]+:|[^\W\d]+(?=\d))?(?P<ip>\d{1,3}(?:\.\d{1,3}){3})"
    r"(?::\d+)*(?::(?=\s|$))?(?![\w:]|\.\d)"
)
VERSION = re.compile(
    r"\b(?:version|ver|v|release|build|section|mục|phần|oid|chrome|android|java|python|ios)"
    r"""["'. :=]*$""",
    re.IGNORECASE,
)
NETWORK = re.compile(r"(?:\[|\b(?:ip|host|bind|listen|addr|address)[ :=]*)$", re.IGNORECASE)
PHONE_CUE = re.compile(r"\b(?:tel|phone|call|sđt|hotline|zalo)[ :=]*$", re.IGNORECASE)
US_PHONE = re.compile(r"(?:\([2-9]\d\d\) ?|[2-9]\d\d[-. ])[2-9]\d\d[-. ]\d{4}")


def _emails(text: str):
    for match in EMAIL.finditer(text):
        local, domain = match.groups()
        if local == "git" and text.startswith(":", match.end()):
            continue
        domain = domain.rstrip(".")
        domain = re.sub(r"(\.[a-zA-Z]{2,})-[^.]+$", r"\1", domain)
        start = match.start() + len(local) - len(local.lstrip("-"))
        local = local.lstrip("-")
        labels = domain.split(".")
        if (
            not local
            or local.startswith(".")
            or local.endswith(".")
            or ".." in local
            or len(local) + 1 + len(domain) > 254
            or len(labels) < 2
            or not all(LABEL.fullmatch(label) for label in labels)
            or not labels[-1].isalpha()
            or len(labels[-1]) < 2
        ):
            continue
        yield Candidate("EMAIL", start, match.start(2) + len(domain))


def _addresses(text: str):
    for m in ADDRESS.finditer(text):
        value = m["literal"].rstrip(".")
        start = m.start("literal")
        if ":" not in value or len(value) > 48:
            continue
        if value.lower().startswith("db:") and ":" in value[3:]:
            try:
                ipaddress.IPv6Address(value[3:])
            except ValueError:
                pass
            else:
                start += 3
                value = value[3:]
        if (
            value.endswith("::")
            and value.count(":") == 2
            and not NETWORK.search(text[max(0, start - 32) : start])
            and not text.startswith("/", start + len(value))
        ):
            continue
        try:
            ipaddress.IPv6Address(value)
        except ValueError:
            continue
        yield Candidate("IP_ADDRESS", start, start + len(value))


def _ipv4(text):
    for m in V4.finditer(text):
        a, b = m.span("ip")
        if VERSION.search(text[max(0, a - 40) : a]):
            continue
        try:
            ipaddress.IPv4Address(m["ip"])
        except ValueError:
            continue
        yield Candidate("IP_ADDRESS", a, b)


def _phones(text: str, region: str, fallback=False):
    # Invalid candidates must not exhaust a small retry budget before end of input.
    for phone in phonenumbers.PhoneNumberMatcher(text, region, max_tries=10**12):
        if fallback and not (
            (region == "US" and US_PHONE.fullmatch(phone.raw_string))
            or PHONE_CUE.search(text[max(0, phone.start - 32) : phone.start])
        ):
            continue
        if phonenumbers.is_valid_number(phone.number):
            # libphonenumber may include a surrounding opening bracket but
            # exclude its closer. Preserve balanced area codes inside the number.
            start = phone.start
            raw = phone.raw_string
            closer = {"(": ")", "[": "]", "（": "）", "［": "］"}.get(raw[0])
            if closer and raw.count(raw[0]) > raw.count(closer):
                start += 1
                while start < phone.end and text[start].isspace():
                    start += 1
            yield Candidate("PHONE", start, phone.end)


def _gaps(text: str, spans: list[Candidate]):
    """Unclaimed slices with their original code point offsets, in order."""
    cursor = 0
    for span in spans:
        if cursor < span.start:
            yield cursor, text[cursor : span.start]
        cursor = span.end
    if cursor < len(text):
        yield cursor, text[cursor:]


def structured(text: str, region: str, fallbacks=("US", "GB")) -> list[Candidate]:
    # Fold format controls only in the matching view. Map both ends independently.
    indices = [i for i, c in enumerate(text) if unicodedata.category(c) != "Cf"]
    view = "".join(text[i] for i in indices)
    occupied = []
    for scan in (sensitive, _emails, _addresses, _ipv4):
        additions = []
        for base, gap in _gaps(view, occupied):
            for c in sorted(scan(gap), key=lambda h: h.start):
                a, b = base + c.start, base + c.end
                if additions and additions[-1].end > a:
                    # Overlapping sensitive formats must keep their union covered.
                    prev = additions[-1]
                    additions[-1] = Candidate(prev.type, prev.start, max(b, prev.end))
                else:
                    additions.append(Candidate(c.type, a, b))
        occupied = resolve(view, occupied + additions)
    for country in dict.fromkeys((region, *fallbacks)):
        phones = [
            Candidate(c.type, base + c.start, base + c.end)
            for base, gap in _gaps(view, occupied)
            for c in _phones(gap, country, country != region)
        ]
        occupied = resolve(view, occupied + phones)
    return [Candidate(c.type, indices[c.start], indices[c.end - 1] + 1) for c in occupied]


def _person_document(nlp, text: str, spans: list[Candidate]):
    """Reserve validated ranges before NER without changing any input characters."""
    from spacy.tokens import Doc

    doc = nlp.make_doc(text)
    if not spans:
        return doc

    blocked = [doc.char_span(c.start, c.end) for c in spans]
    if all(span is not None for span in blocked):
        doc.set_ents([], blocked=blocked, default="unmodified")
        return doc

    # A single tokenizer token can cover parts of several fields. Split only at
    # required boundaries. Expanding a blocked span could hide an adjacent name.
    boundaries = iter(sorted({i for span in spans for i in (span.start, span.end)}))
    boundary = next(boundaries, len(text))
    words, spaces = [], []
    for token in doc:
        start = token.idx
        end = start + len(token)
        while boundary < end:
            if start < boundary:
                words.append(text[start:boundary])
                spaces.append(False)
                start = boundary
            boundary = next(boundaries, len(text))
        words.append(text[start:end])
        spaces.append(bool(token.whitespace_))
    doc = Doc(nlp.vocab, words=words, spaces=spaces)
    blocked = [doc.char_span(c.start, c.end) for c in spans]
    if doc.text != text or any(span is None for span in blocked):
        raise ValueError("Structured token alignment failed")
    doc.set_ents([], blocked=blocked, default="unmodified")
    return doc


class LocalDetector:
    def __init__(self, region="VN"):
        import en_core_web_sm

        self.region = region
        self.lock = Lock()
        self.nlp = en_core_web_sm.load(
            exclude=["parser", "tagger", "lemmatizer", "attribute_ruler"]
        )
        if "PERSON" not in self.nlp.get_pipe("ner").labels:
            raise RuntimeError()
        self.nlp.max_length = 1_000_000
        example = "test@example.org +1 202-555-0147 and 192.0.2.1 or ::1"
        if [c.type for c in self.detect(example, "en") if c.type != "PERSON"] != [
            "EMAIL",
            "PHONE",
            "IP_ADDRESS",
            "IP_ADDRESS",
        ]:
            raise RuntimeError()

    def names(self, doc, language):
        return [
            Candidate("PERSON", e.start_char, e.end_char) for e in doc.ents if e.label_ == "PERSON"
        ]

    def detect(self, text, language):
        spans = structured(text, self.region)
        with self.lock, self.nlp.memory_zone():
            doc = self.nlp(_person_document(self.nlp, text, spans))
            names = self.names(doc, language)
            del doc
        return repeated_names(text, names + spans)
