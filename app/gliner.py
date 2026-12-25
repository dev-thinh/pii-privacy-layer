"""Local multilingual PERSON detection with bounded, overlapping ONNX windows."""

import re
import unicodedata
from threading import Lock

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from .assets import ROOT, verify_assets
from .core import Candidate, resolve
from .detection import structured
from .list_context import reconcile

# Limits from the pinned GLiNER span graph and its encoder.
MAX_IDS = 512
MAX_WORDS = 384
WIDTH = 12
PROMPT = ["<<ENT>>", "person", "<<SEP>>"]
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
    def __init__(self, region="VN"):
        verify_assets()
        self.region = region
        self.lock = Lock()
        self.tokenizer = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        prompt = self.tokenizer.encode(PROMPT, is_pretokenized=True)
        self.prefix, self.suffix = prompt.ids[:-1], prompt.ids[-1:]
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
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

    def _predict(self, pieces):
        n = len(pieces)
        ids = list(self.prefix)
        mask = [0] * len(ids)
        for i, word in enumerate(pieces, 1):
            ids.extend(word)
            mask.extend([i] + [0] * (len(word) - 1))
        ids.extend(self.suffix)
        mask.extend([0] * len(self.suffix))
        starts = np.repeat(np.arange(n, dtype=np.int64), WIDTH)
        ends = starts + np.tile(np.arange(WIDTH, dtype=np.int64), n)
        indices = np.stack([starts, ends], axis=1)[None, :, :]
        valid = (ends < n)[None, :]
        indices[~valid] = 0
        scores = self.model.run(
            ["logits"],
            dict(
                input_ids=np.array([ids], np.int64),
                attention_mask=np.ones((1, len(ids)), np.int64),
                words_mask=np.array([mask], np.int64),
                text_lengths=np.array([[n]], np.int64),
                span_idx=indices,
                span_mask=valid,
            ),
        )[0]
        if scores.shape != (1, n, WIDTH, 1) or not np.isfinite(scores).all():
            raise ValueError("Invalid model output")
        logits = scores[0, :, :, 0]
        for left, delta in np.argwhere((logits > 0) & valid.reshape(n, WIDTH)):
            yield int(left), int(left + delta), float(logits[left, delta])

    def _names(self, text):
        pieces, offsets = self._encode(text)
        scores = {}
        breaks = {}
        for i in range(1, len(offsets)):
            gap = text[offsets[i - 1][1] : offsets[i][0]]
            if "\n" in gap or "\r" in gap:
                breaks[i] = 1 + int(gap.count("\n") > 1 or gap.count("\r") > 1)
        for start, end in windows(pieces, MAX_IDS - len(self.prefix) - len(self.suffix), breaks):
            for left, right, score in self._predict(pieces[start:end]):
                span = offsets[start + left][0], offsets[start + right][1]
                scores[span] = max(score, scores.get(span, 0))
        # Decode a single flat set across all windows, using the highest
        # logit for duplicate proposals and longer spans to break ties.
        occupied = bytearray(len(text))
        for a, b in sorted(scores, key=lambda p: (-scores[p], p[0] - p[1], p[0])):
            if not any(occupied[a:b]):
                occupied[a:b] = b"\x01" * (b - a)
                yield Candidate("PERSON", a, b)

    def detect(self, text, language):
        spans = structured(text, self.region)
        with self.lock:
            spans.extend(self._names(text))
            hits = resolve(text, spans)
            if "\n" in text or "\r" in text:
                return resolve(text, reconcile(text, hits, WIDTH, self._names))
            return hits
