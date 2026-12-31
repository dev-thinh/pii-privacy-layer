"""High-priority structured spans. Context is evidence of sensitivity, not proof of issuance."""

import re

from .core import Candidate

SECRET = re.compile(
    r"-----BEGIN (?P<key>(?:[A-Z0-9]+ )*PRIVATE KEY)-----[\s\S]*?"
    r"-----END (?P=key)-----"
    r"|\b[a-zA-Z][\w+.-]{0,31}://[^\s/@?#]*:[^\s/@?#]+@(?:\[[^\]\s]+\]|[\w.-]+)(?::\d+)?"
    r"|\b(?i:Bearer)[ \t]+[\w.~+/-]{8,}=*"
    r"|\b(?:sk-|ghp_|glpat-|xox[baprs]-|AIza)[a-zA-Z0-9_-]{12,}"
    r"|\bAKIA[A-Z0-9]{16}\b"
    r"|\beyJ[\w-]+\.[\w-]+\.[\w-]+"
)
IDENTIFIER = re.compile(
    r"\b(?:(?P<tax>mst|mã số thuế|tax(?: id)?)|(?P<bank>stk|(?:số )?tài khoản|account(?: number)?)"
    r"|(?P<id>cccd|cmnd|(?:thẻ )?căn cước(?: công dân)?|số định danh))\b"
    r"(?:[ \t]+[^\W\d_]+){0,4}[ \t:=#-]*"
    r"(?P<number>\d{6,19}(?:-\d{3})?)(?!\d)",
    re.IGNORECASE,
)
MAC = re.compile(
    r"(?:(?<=mac:)|(?<![\w:]))[a-f\d]{2}([:-])(?:[a-f\d]{2}\1){4}[a-f\d]{2}(?![\w:])", re.IGNORECASE
)
CARD = re.compile(r"(?<!\d)(?:[0-9][ -]?){12,18}[0-9](?!\d)")


def payment_card(value):
    digits = value.replace(" ", "").replace("-", "")
    n = len(digits)
    prefix = int(digits[:4])
    supported = (
        (digits.startswith("4") and n in (13, 16, 19))
        or (n == 16 and (5100 <= prefix <= 5599 or 2221 <= prefix <= 2720))
        or (n == 15 and digits.startswith(("34", "37")))
        or (
            16 <= n <= 19
            and (
                digits.startswith(("6011", "65", "62"))
                or 3528 <= prefix <= 3589
                or 6440 <= prefix <= 6499
            )
        )
        or (n == 14 and (3000 <= prefix <= 3059 or digits.startswith(("36", "38"))))
    )
    total = 0
    for i, char in enumerate(reversed(digits)):
        d = int(char) * (1 + i % 2)
        total += d if d < 10 else d - 9
    return supported and total % 10 == 0


def sensitive(text):
    for match in SECRET.finditer(text):
        yield Candidate("SECRET", *match.span())
    for match in IDENTIFIER.finditer(text):
        value = match["number"].replace("-", "")
        if match["tax"] and len(value) in (10, 13):
            kind = "VN_TAX_ID"
        elif match["bank"]:
            kind = "BANK_ACCOUNT"
        elif match["id"] and len(value) in (9, 12):
            kind = "VN_NATIONAL_ID"
        else:
            continue
        yield Candidate(kind, *match.span("number"))
    for match in MAC.finditer(text):
        yield Candidate("MAC_ADDRESS", *match.span())
    for match in CARD.finditer(text):
        if payment_card(match[0]):
            yield Candidate("CREDIT_CARD", *match.span())
