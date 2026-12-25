from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import SpacyRecognizer

from app.detection import Candidate, LocalDetector


class Presidio(LocalDetector):
    def __init__(self):
        self.engine = None
        super().__init__()
        nlp = SpacyNlpEngine()
        nlp.nlp = {"en": self.nlp}
        registry = RecognizerRegistry(recognizers=[SpacyRecognizer(supported_entities=["PERSON"])])
        self.engine = AnalyzerEngine(registry=registry, nlp_engine=nlp)

    def names(self, doc, language):
        if self.engine is None:
            return super().names(doc, language)
        artifacts = self.engine.nlp_engine._doc_to_nlp_artifact(doc, language)
        return [
            Candidate("PERSON", r.start, r.end)
            for r in self.engine.analyze(
                text=doc.text, language=language, entities=["PERSON"], nlp_artifacts=artifacts
            )
        ]
