"""Cross-encoder reranker (query, document) -> relevance logit. Optional: disabled if model can't load."""
import math

from app.core.logging import get_logger
from app.core.net import use_system_certificates

log = get_logger(__name__)


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def calibrated(logit: float) -> float:
    """Map ms-marco cross-encoder logits to [0,1]. Centre/scale fitted on eval data:
    out-of-scope queries score <= -10, relevant incident queries >= -6.5."""
    return sigmoid((logit + 8.0) / 2.0)


class Reranker:
    def __init__(self, model_name: str, enabled: bool = True):
        self.model, self.name = None, model_name
        if not enabled:
            return
        use_system_certificates()
        try:
            from sentence_transformers import CrossEncoder

            self.model = CrossEncoder(model_name, device="cpu", max_length=256)
            log.info(f"Reranker loaded: {model_name}")
        except Exception as e:
            log.warning(f"Reranker unavailable ({e.__class__.__name__}) - continuing without reranking")

    @property
    def available(self) -> bool:
        return self.model is not None

    def score(self, query: str, docs: list[str]) -> list[float]:
        if not docs:
            return []
        return [float(s) for s in self.model.predict([(query, d) for d in docs], batch_size=32, show_progress_bar=False)]
