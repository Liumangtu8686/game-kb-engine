import logging
import os
import threading
from typing import Any
import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from transformers import AutoModelForSequenceClassification, AutoTokenizer

logger = logging.getLogger(__name__)
MODEL_PATH = os.getenv("RERANK_MODEL_PATH", "BAAI/bge-reranker-v2-m3").strip()
LOCAL_FILES_ONLY = os.getenv("RERANK_LOCAL_FILES_ONLY", "").strip().lower() in {"1", "true", "yes"} or os.path.isdir(MODEL_PATH)
DEVICE = os.getenv("RERANK_DEVICE", "cuda" if torch.cuda.is_available() else "cpu").strip().lower()
BATCH_SIZE = max(1, int(os.getenv("RERANK_BATCH_SIZE", "1")))
MAX_LENGTH = max(64, int(os.getenv("RERANK_MAX_LENGTH", "512")))
MAX_CONCURRENCY = max(1, min(16, int(os.getenv("RERANK_MAX_CONCURRENCY", "1"))))

tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH, local_files_only=LOCAL_FILES_ONLY)
model = AutoModelForSequenceClassification.from_pretrained(
    MODEL_PATH,
    dtype=torch.float16 if DEVICE == "cuda" else torch.float32,
    local_files_only=LOCAL_FILES_ONLY,
).to(DEVICE).eval()

infer_semaphore = threading.BoundedSemaphore(MAX_CONCURRENCY)
app = FastAPI()


class RerankRequest(BaseModel):
    model: str = "BAAI/bge-reranker-v2-m3"
    query: str
    documents: list[Any]
    top_n: int | None = None


@app.get("/health")
def health():
    return {
        "status": "ok",
        "device": DEVICE,
        "model_path": MODEL_PATH,
        "batch_size": BATCH_SIZE,
        "max_length": MAX_LENGTH,
        "max_concurrency": MAX_CONCURRENCY,
    }


@app.post("/v1/rerank")
def rerank(req: RerankRequest):
    if not req.documents:
        return {"model": req.model, "results": []}

    texts = [d if isinstance(d, str) else d.get("text", "") for d in req.documents]
    pairs = [[req.query, t] for t in texts]
    scores: list[float] = []

    try:
        with infer_semaphore, torch.inference_mode():
            for i in range(0, len(pairs), BATCH_SIZE):
                batch = pairs[i : i + BATCH_SIZE]
                inputs = tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=MAX_LENGTH,
                    return_tensors="pt",
                ).to(DEVICE)
                logits = model(**inputs, return_dict=True).logits.view(-1).float()
                scores.extend(torch.sigmoid(logits).cpu().tolist())
    except RuntimeError as exc:
        if "out of memory" in str(exc).lower() and DEVICE.startswith("cuda"):
            torch.cuda.empty_cache()
            logger.exception("local rerank CUDA out of memory (max_concurrency=%d)", MAX_CONCURRENCY)
            raise HTTPException(
                status_code=503,
                detail=(
                    "本地精排 GPU 显存不足：请保持 RERANK_MAX_CONCURRENCY=1，或设置 RERANK_DEVICE=cpu、"
                    "降低 RERANK_BATCH_SIZE/RERANK_MAX_LENGTH 后重启服务。"
                ),
            ) from exc
        raise

    ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
    if req.top_n is not None:
        ranked = ranked[: req.top_n]

    return {
        "model": req.model,
        "results": [
            {"index": idx, "relevance_score": round(score, 6)}
            for idx, score in ranked
        ],
    }
