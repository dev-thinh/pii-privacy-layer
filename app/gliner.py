"""Local multilingual PERSON detection with bounded, overlapping ONNX windows."""

import math
import re
import unicodedata
from itertools import batched
from threading import Lock

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from .assets import ROOT, verify_assets
from .contracts import Suggestion
from .core import Candidate, Detections, resolve
from .detection import structured
from .list_context import reconcile
from .local_context import recheck
from .names import clean_people, exact_repeats

# Limits from the pinned GLiNER span graph and its encoder.
MAX_IDS = 512
MAX_WORDS = 384
WIDTH = 12
# Below zero, only propose a local check. Acceptance always requires a positive logit.
RECHECK_FLOOR = -1.0
DEFAULT_LABELS = ("person",)
WORD = re.compile(r"\w+(?:[-_]\w+)*|\S")


def words(text):
    """Keep combining marks attached and normalize only the model's view."""
    # Substitute marks one-for-one for token boundary discovery, keeping offsets.
    view = "".join("_" if unicodedata.category(c).startswith("M") else c for c in text)
    for match in WORD.finditer(view):
        start, end = match.span()
        yield start, end, unicodedata.normalize("NFC", text[start:end])


def windows(pieces, budget, breaks=None):
    """Emit complete word ranges with context on both sides of a seam."""
    start = 0
    while start < len(pieces):
        end, remaining = start, budget
        while end < min(len(pieces), start + MAX_WORDS) and len(pieces[end]) <= remaining:
            remaining -= len(pieces[end])
            end += 1
        if end == start:
            raise ValueError("Invalid word width")
        if breaks and end < len(pieces):
            # Prefer a nearby paragraph or line end while retaining most context.
            floor = max(start + 2 * WIDTH, end - (end - start) // 4)
            end = max(range(floor, end + 1), key=lambda i: (breaks.get(i, 0), i), default=end)
        yield start, end
        if end == len(pieces):
            return
        start = end - min(2 * WIDTH, (end - start) // 2)


class MultilingualDetector:
    def __init__(
        self,
        region="VN",
        *,
        intra_op_threads=1,
        fallbacks=("US", "GB"),
        batch_size=1,
        labels=DEFAULT_LABELS,
        margin=0.0,
    ):
        verify_assets()
        self.region = region
        self.fallbacks = fallbacks
        self.batch_size = batch_size
        self.labels = labels
        self.margin = margin
        self.lock = Lock()
        self.tokenizer = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        prompt_words = [w for label in labels for w in ("<<ENT>>", label)] + ["<<SEP>>"]
        prompt = self.tokenizer.encode(prompt_words, is_pretokenized=True)
        self.prefix, self.suffix = prompt.ids[:-1], prompt.ids[-1:]
        options = ort.SessionOptions()
        options.intra_op_num_threads = intra_op_threads
        options.inter_op_num_threads = 1
        options.log_severity_level = 4
        self.model = ort.InferenceSession(
            str(ROOT / "model_fp16.onnx"),
            options,
            providers=["CPUExecutionProvider"],
            # ORT 1.23.2 cannot fuse this export's mixed-precision LayerNorm.
            disabled_optimizers=["SimplifiedLayerNormFusion"],
        )
        probe = "Please contact Maya Wright at test@example.org or +1 202-555-0147 from ::1."
        if [c.type for c in self.detect(probe, "en")] != ["PERSON", "EMAIL", "PHONE", "IP_ADDRESS"]:
            raise RuntimeError("Detector self-test failed")

    def _encode(self, text):
        source = list(words(text))
        if not source:
            return [], []
        encoded = self.tokenizer.encode(
            [w[2] for w in source], is_pretokenized=True, add_special_tokens=False
        )
        grouped = [[] for _ in source]
        for token, index in zip(encoded.ids, encoded.word_ids, strict=True):
            grouped[index].append(token)
        pieces, offsets = [], []
        # Exceptionally long identifiers can exceed an entire window. Retain
        # every subword and protect the entire source word on any prediction.
        budget = MAX_IDS - len(self.prefix) - len(self.suffix)
        for ids, (a, b, _) in zip(grouped, source, strict=True):
            if not ids:
                raise ValueError("Missing word alignment")
            for i in range(0, len(ids), budget):
                pieces.append(ids[i : i + budget])
                offsets.append((a, b))
        return pieces, offsets

    def _batch(self, rows, threshold):
        n = max(map(len, rows))
        length = max(sum(map(len, row)) for row in rows) + len(self.prefix) + len(self.suffix)
        shape = len(rows), length
        ids = np.full(shape, self.tokenizer.token_to_id("[PAD]"), np.int64)
        attention = np.zeros(shape, np.int64)
        mask = np.zeros(shape, np.int64)
        lengths = np.array([[len(row)] for row in rows], np.int64)
        for i, row in enumerate(rows):
            tokens = list(self.prefix)
            for j, word in enumerate(row, 1):
                mask[i, len(tokens)] = j
                tokens.extend(word)
            tokens.extend(self.suffix)
            ids[i, : len(tokens)] = tokens
            attention[i, : len(tokens)] = 1
        starts = np.repeat(np.arange(n, dtype=np.int64), WIDTH)
        ends = starts + np.tile(np.arange(WIDTH, dtype=np.int64), n)
        indices = np.stack([starts, ends], axis=1)[None].repeat(len(rows), axis=0)
        valid = ends < lengths
        indices[~valid] = 0
        scores = self.model.run(
            ["logits"],
            dict(
                input_ids=ids,
                attention_mask=attention,
                words_mask=mask,
                text_lengths=lengths,
                span_idx=indices,
                span_mask=valid,
            ),
        )[0]
        if scores.shape != (len(rows), n, WIDTH, len(self.labels)) or not np.isfinite(scores).all():
            raise ValueError("Invalid model output")
        for i in range(len(rows)):
            logits = scores[i, :, :, 0]
            accept = (logits > threshold) & valid[i].reshape(n, WIDTH)
            if len(self.labels) > 1:
                accept &= logits > scores[i, :, :, 1:].max(axis=-1) + self.margin
            yield [
                (int(a), int(a + delta), float(logits[a, delta]))
                for a, delta in np.argwhere(accept)
            ]

    def _names(self, text, weak=None):
        pieces, offsets = self._encode(text)
        scores = {}
        breaks = {}
        for i in range(1, len(offsets)):
            gap = text[offsets[i - 1][1] : offsets[i][0]]
            if "\n" in gap or "\r" in gap:
                breaks[i] = 1 + int(gap.count("\n") > 1 or gap.count("\r") > 1)
        chunks = windows(pieces, MAX_IDS - len(self.prefix) - len(self.suffix), breaks)
        for group in batched(chunks, self.batch_size):
            rows = [pieces[a:b] for a, b in group]
            predictions = self._batch(rows, RECHECK_FLOOR if weak is not None else 0)
            for (start, _), row in zip(group, predictions, strict=True):
                for left, right, score in row:
                    span = offsets[start + left][0], offsets[start + right][1]
                    if score <= 0:
                        if weak is not None:
                            weak[span] = max(score, weak.get(span, RECHECK_FLOOR))
                        continue
                    scores[span] = max(score, scores.get(span, 0))
        yield from self._decode(text, scores)

    @staticmethod
    def _decode(text, scores):
        # Decode a single flat set across all windows, using the highest
        # logit for duplicate proposals and longer spans to break ties.
        occupied = bytearray(len(text))
        for a, b in sorted(scores, key=lambda p: (-scores[p], p[0] - p[1], p[0])):
            if not any(occupied[a:b]):
                occupied[a:b] = b"\x01" * (b - a)
                yield Candidate("PERSON", a, b, "ner", 1 / (1 + math.exp(-scores[a, b])))

    def _local_batch(self, views):
        for group in batched(views, self.batch_size):
            encoded = [self._encode(t) for t in group]
            budget = MAX_IDS - len(self.prefix) - len(self.suffix)
            if any(not p or sum(map(len, p)) > budget for p, _ in encoded):
                for t in group:
                    yield list(self._names(t))
                continue
            rows = self._batch([p for p, _ in encoded], 0)
            for t, (_, offsets), row in zip(group, encoded, rows, strict=True):
                scores = {(offsets[a][0], offsets[b][1]): s for a, b, s in row}
                yield list(self._decode(t, scores))

    def detect(self, text, language):
        fields = structured(text, self.region, self.fallbacks)
        with self.lock:
            weak = {}
            people = clean_people(text, self._names(text, weak), fields)
            hits = resolve(text, fields + people)
            if re.search(r"[\r\n|\t;•,]", text):
                hits = resolve(text, reconcile(text, hits, WIDTH, self._names))
            hits = exact_repeats(text, hits)
            hits = resolve(text, recheck(text, hits, weak, words, self._names, self._local_batch))
        suggestions = []
        occupied = bytearray(len(text))
        for hit in hits:
            occupied[hit.start : hit.end] = b"\x01" * (hit.end - hit.start)
        for (a, b), score in sorted(weak.items(), key=lambda item: -item[1]):
            if not any(occupied[a:b]) and any(c.isalpha() for c in text[a:b]):
                suggestions.append(Suggestion(start=a, end=b, score=1 / (1 + math.exp(-score))))
                occupied[a:b] = b"\x01" * (b - a)
                if len(suggestions) == 64:
                    break
        return Detections(hits, suggestions)
