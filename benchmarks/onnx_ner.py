"""Single-window CPU evaluation adapters. No hub API or remote code loading."""

import json
import re

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from app.core import Candidate
from app.detection import structured
from app.names import repeated_names
from benchmarks.models import prepare


class OnnxDetector:
    def __init__(self, backend):
        self.backend = backend
        root = prepare(backend)
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tokenizer.no_truncation()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        graph = "model.onnx" if backend == "gliner" else "model_quantized.onnx"
        self.model = ort.InferenceSession(
            str(root / graph), options, providers=["CPUExecutionProvider"]
        )
        if backend == "xlm":
            self.labels = json.loads((root / "config.json").read_text())["id2label"]

    def _run(self, encoded, **extra):
        if len(encoded.ids) > 512:
            raise ValueError("Input exceeds the research adapter window")
        ids = np.array([encoded.ids], dtype=np.int64)
        return self.model.run(
            ["logits"], dict(input_ids=ids, attention_mask=np.ones_like(ids), **extra)
        )[0][0]

    def _xlm(self, text):
        encoded = self.tokenizer.encode(text)
        labels = self._run(encoded).argmax(-1)
        start = end = None
        for index, (left, right) in zip(labels, encoded.offsets, strict=True):
            tag = self.labels[str(index)]
            # XLM-R can repeat B-PER on successive pieces of one word.
            # Use the first piece's decision for contiguous letter fragments.
            if (
                start is not None
                and left == end
                and 0 < left < len(text)
                and text[left - 1].isalnum()
                and text[left].isalnum()
            ):
                tag = "I-PER"
            if start is not None and tag != "I-PER":
                yield Candidate("PERSON", start, end)
                start = None
            if tag in ("B-PER", "I-PER") and left < right:
                if start is None:
                    start = left
                end = right
        if start is not None:
            yield Candidate("PERSON", start, end)

    def _gliner(self, text):
        words = list(re.finditer(r"\w+(?:[-_]\w+)*|\S", text))
        n = len(words)
        if not n:
            return
        if n > 384:
            raise ValueError("Input exceeds the research adapter word limit")
        prompt = ["<<ENT>>", "person", "<<SEP>>"]
        encoded = self.tokenizer.encode(prompt + [w.group() for w in words], is_pretokenized=True)
        mask = np.zeros((1, len(encoded.ids)), np.int64)
        previous = None
        for pos, word in enumerate(encoded.word_ids):
            if word is not None and word >= len(prompt) and word != previous:
                mask[0, pos] = word - len(prompt) + 1
            previous = word
        if np.count_nonzero(mask) != n:
            raise ValueError("Incomplete word alignment")
        width = 12
        starts = np.repeat(np.arange(n), width)
        ends = starts + np.tile(np.arange(width), n)
        indices = np.stack([starts, ends], axis=1)[None, :, :]
        valid = (ends < n)[None, :]
        indices[~valid] = 0
        scores = self._run(
            encoded,
            words_mask=mask,
            text_lengths=np.array([[n]], dtype=np.int64),
            span_idx=indices,
            span_mask=valid,
        )[:, :, 0]
        taken = set()
        # Positive logit means probability above 0.5. Flat, highest-confidence spans.
        for left, delta in sorted(np.argwhere(scores > 0), key=lambda k: -scores[tuple(k)]):
            right = int(left + delta)
            positions = range(int(left), right + 1)
            if right < n and taken.isdisjoint(positions):
                taken.update(positions)
                yield Candidate("PERSON", words[left].start(), words[right].end())

    def detect(self, text, language):
        spans = structured(text, "VN")
        names = self._gliner if self.backend == "gliner" else self._xlm
        return repeated_names(text, spans + list(names(text)))
