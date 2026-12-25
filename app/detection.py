"""Local inference only. No model discovery, download or DNS lookup."""

import ipaddress
import re
from threading import Lock

import phonenumbers

from .core import Candidate, resolve
from .names import repeated_names

EMAIL = re.compile(
    r"(?<![\w.+%@-])([a-zA-Z0-9_%+.-][a-zA-Z0-9_%+.'-]{0,63})@([a-zA-Z0-9.-]{1,254})(?![\w@.-])"
)
LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
# Only an unambiguous, non-hexadecimal field label can consume a colon.
# Otherwise keep the entire address candidate for IPv6 validation.
ADDRESS = re.compile(
    r"(?<![\w.:])(?:[a-fA-F0-9]*+[g-zG-Z_]\w*+:)?(?P<literal>[a-fA-F0-9:.]++)(?!\w)"
)


def _emails(text: str):
    for match in EMAIL.finditer(text):
        local, domain = match.groups()
        domain = domain.removesuffix(".")
        labels = domain.split(".")
        if (
            local.startswith(".")
            or local.endswith(".")
            or ".." in local
            or len(local) + 1 + len(domain) > 254
            or len(labels) < 2
            or not all(LABEL.fullmatch(label) for label in labels)
            or not labels[-1].isalpha()
            or len(labels[-1]) < 2
        ):
            continue
        yield Candidate("EMAIL", match.start(), match.start(2) + len(domain))


def _addresses(text: str):
    for m in ADDRESS.finditer(text):
        value = m["literal"].removesuffix(".")
        if "." in value and value.count(":") == 1:
            host, port = value.split(":")
            if port.isdecimal() or not port:
                value = host
        if not 2 <= len(value) <= 45 or not (":" in value or "." in value):
            continue
        try:
            ipaddress.ip_address(value)
        except ValueError:
            continue
        start = m.start("literal")
        yield Candidate("IP_ADDRESS", start, start + len(value))


def _phones(text: str, region: str):
    # Invalid candidates must not exhaust a small retry budget before end of input.
    for phone in phonenumbers.PhoneNumberMatcher(text, region, max_tries=10**12):
        # Dotted quads, with or without a network prefix, are address syntax.
        if re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?:/[0-9]{1,3})?", phone.raw_string):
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


def structured(text: str, region: str) -> list[Candidate]:
    # Complete addresses are atomic: their digits must not become part of a
    # neighboring phone match, even when separated by whitespace only.
    emails = list(_emails(text))
    addresses = [
        Candidate(c.type, base + c.start, base + c.end)
        for base, gap in _gaps(text, emails)
        for c in _addresses(gap)
    ]
    occupied = resolve(text, emails + addresses)
    phones = [
        Candidate(c.type, base + c.start, base + c.end)
        for base, gap in _gaps(text, occupied)
        for c in _phones(gap, region)
    ]
    return resolve(text, occupied + phones)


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
