"""Deterministic synthetic evaluation data. Spans come from insertion, never from inference."""

import json
import random
import string
import unicodedata
from pathlib import Path

OUTPUT = Path("tests/synthetic_v2.jsonl")
# Separate vocabularies and templates. No names are taken from a source of personal data.
EN_FIRST = (
    "Alma Hugh Blake Opal Beth Milo Ivo Fiona Rowan Cora",
    "Wren Jasper Mina Byron April Luka Isabel Stella Ethan Nina Elliot Finn Ruby Felix Jonah Leah Oscar Eva Luca Irene",
)
EN_LAST = (
    "Everett Fox Banks Hudson Archer Sharp Kent Dean Grey Hart",
    "Dawson Porter Bishop Fields Forrest Drake Grant Nash Holt Park Bell Dunn Hayes Quinn Cole Stone Watts Marsh King Hall",
)
VN_LAST = ("Hồ Đinh Đào Tạ Đỗ", "Phan Võ Lưu Tô Lê Bùi Đặng Vũ Trần Hà")
VN_MID = ("Nhật Hà Minh Thanh Hồng", "Ngọc Gia Quốc Đình Thiên Hữu Kim Thị Hải Đức")
VN_FIRST = (
    "Đông Tâm Hiếu Diệp Bình Hằng Phú",
    "Sơn Chi Trang Tú Hạnh Liên Khoa Thiện Huệ Quý Huy Lan Vy Tuấn Như Thanh Lộc Quỳnh",
)
PROSE = (
    [
        "Please thank {a}.",
        "{a} is due tomorrow.",
        "I spoke with {a} today.",
        "Invite {a} and {b}.",
        "Ask {a} to call {b}.",
        "{a} was here. Ask {a}.",
    ],
    [
        "The next shift belongs to {a}.",
        "Our reviewer, {a}, approved it.",
        "Has {a} seen the report?",
        "On Friday {a} called {b}.",
        "Write a welcome note for {a} and {b}.",
        "{a} replied to {b}. Can {a} attend?",
        "Copy {a} on the invoice for {b}.",
        "🙂 Could you brief {a}?",
        "Yesterday I met {a} near reception.",
        "The file was prepared by {a} for {b}.",
    ],
)
LAYOUT = (
    [
        "Email {a} at {mail}. Call {tel}. Check {ip}.",
        "[{a}] | {tel} | {mail} | {ip}",
        "User={a}; address={ip}; email={mail}; phone={tel}",
        "{mail} {tel} {ip} {a}",
    ],
    [
        "From: {a} <{mail}>\nBackup: {tel} via {ip}",
        "{a},{mail},{tel},{ip}",
        "| {a} | {ip} | {mail} | {tel} |",
        '{{"who":"{a}","phone":"{tel}","host":"{ip}","to":"{mail}"}}',
        "Contact:{a};Phone:{tel};IP:{ip};Email:{mail}",
        "Reach {a} ({tel}) at <{mail}>. Source [{ip}].",
        "[07:32] {a}: {mail} / {ip} / [{tel}]",
        "({ip}) {a}\t{tel}\t{mail}",
        "Email {a} at {mail}. CC {mail}. Call {tel} on node:{ip}.",
        "INSERT INTO log VALUES ('{a}', '{tel}', '{ip}', '{mail}');",
    ],
)
CONTROL = (
    [
        "Build {n}.2.1 is ready.",
        "Unusable: 999.3.2.{n} or x@@bad.test.",
        "Meeting {n} moved to May.",
        "There are {n} green chairs.",
    ],
    [
        "The ticket ID is TX-{n:05d}.",
        "Could you review version 3.{n}.0?",
        "Queue {n}: Orange, Silver and Gold.",
        "Invoice {n} was paid in June.",
        "Invalid host 300.0.{n}.1 and a..b@example.org.",
        "Move {n} packages from Lima to Rome.",
        "Log {n}: 2001:db8:::bad and missing@.",
        "Report {n} — no changes 🔔",
        "Update {n} from São Paulo and Munich.",
        "Receipt {n}: amount USD 2,130.50.",
    ],
)
PHONES = ("+1 202-555-0147", "+44 20 7946 0958", "+84 912 345 678", "0912 345 678", "0900000000")


def annotate(template, values):
    text = ""
    spans = []
    for piece, key, _, _ in string.Formatter().parse(template):
        text += piece
        if key:
            kind, value = values[key]
            spans.append([kind, len(text), len(text) + len(value)])
            text += value
    return text, spans


def generate():
    rng = random.Random(104729)
    seen = set()
    for split, total in enumerate((20, 80)):

        def pick(pool):
            return rng.choice(pool[split].split())

        def english():
            return pick(EN_FIRST) + " " + pick(EN_LAST)

        def vietnamese():
            return " ".join(pick(p) for p in (VN_LAST, VN_MID, VN_FIRST))

        for category in ("english", "vn", "unicode", "records", "controls"):
            for i in range(total):
                n = split * 20 + i
                while True:
                    a, b = (
                        (english(), english())
                        if category == "english"
                        else (vietnamese(), vietnamese())
                    )
                    template = PROSE[split][i % len(PROSE[split])]
                    if category == "vn" and i % 2:
                        a, b = [
                            unicodedata.normalize("NFKD", v.replace("Đ", "D").replace("đ", "d"))
                            .encode("ascii", "ignore")
                            .decode()
                            for v in (a, b)
                        ]
                    if category == "unicode":
                        if i % 4 == 0:
                            a = unicodedata.normalize("NFD", a)
                        elif i % 4 == 1:
                            b = a.rsplit(" ", 1)[0] + " " + pick(VN_FIRST)
                            if a == b:
                                continue
                        elif i % 4 == 2:
                            a = english() + "-" + pick(EN_LAST)
                        else:
                            a = pick(EN_FIRST) + " O’" + pick(EN_LAST)
                        template = "🔎 {a} | {b} | {a}" if split else "{a} met {b}. Ask {a}."
                    if category == "records":
                        a = english() if i % 2 else a
                        template = LAYOUT[split][i % len(LAYOUT[split])]
                    if category == "controls":
                        template = CONTROL[split][i % len(CONTROL[split])].format(n=n)
                    ip = f"192.0.2.{n + 1}" if i % 3 else f"2001:db8::{n + 1:x}"
                    text, spans = annotate(
                        template,
                        dict(
                            a=("PERSON", a),
                            b=("PERSON", b),
                            tel=("PHONE", PHONES[(i + i // 10) % len(PHONES)]),
                            mail=("EMAIL", f"review+{n}@team.example.org"),
                            ip=("IP_ADDRESS", ip),
                        ),
                    )
                    if text not in seen and a != b:
                        break
                seen.add(text)
                yield dict(
                    id=len(seen),
                    split=("dev", "test")[split],
                    category=category,
                    text=text,
                    expected=spans,
                )


if __name__ == "__main__":
    OUTPUT.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in generate()), encoding="utf8"
    )
