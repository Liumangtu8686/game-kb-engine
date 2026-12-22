"""专用单线程 PyTorch/SentenceTransformer 模型加载与编码执行器（防止 Windows c10.dll 跨线程崩溃）。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import inspect
import logging
import threading
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)

_T = TypeVar("_T")
_EMBED_THREAD_PREFIX = "embed-torch"
_EMBED_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix=_EMBED_THREAD_PREFIX)
_TORCH_CONFIG_LOCK = threading.Lock()
_TORCH_THREADS_CONFIGURED = False
_MODEL_CACHE_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, Any] = {}


def configure_torch_single_thread() -> None:
    """在首次加载或调用 PyTorch 前将线程数锁定为 1（幂等且容错）。"""
    global _TORCH_THREADS_CONFIGURED
    if _TORCH_THREADS_CONFIGURED:
        return
    with _TORCH_CONFIG_LOCK:
        if _TORCH_THREADS_CONFIGURED:
            return
        try:
            import torch

            try:
                torch.set_num_threads(1)
            except RuntimeError as exc:
                logger.debug("torch.set_num_threads(1) skipped: %s", exc)
            try:
                torch.set_num_interop_threads(1)
            except RuntimeError as exc:
                logger.debug("torch.set_num_interop_threads(1) skipped: %s", exc)
        except ImportError:
            pass
        _TORCH_THREADS_CONFIGURED = True


def run_on_embed_thread(fn: Callable[..., _T], *args: Any, **kwargs: Any) -> _T:
    """将模型加载或推理任务串行投递到专用单一 OS 线程执行。"""
    if threading.current_thread().name.startswith(_EMBED_THREAD_PREFIX):
        configure_torch_single_thread()
        return fn(*args, **kwargs)

    def _task() -> _T:
        configure_torch_single_thread()
        return fn(*args, **kwargs)

    return _EMBED_EXECUTOR.submit(_task).result()


def load_model_on_embed_thread(loader: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """在专用单线程上加载 Embedding 模型。"""
    return run_on_embed_thread(loader, *args, **kwargs)


def get_low_mem_embed_model(model_name: str) -> Any:
    """在专用单线程上以 low_cpu_mem_usage=True 懒加载并缓存 SentenceTransformer。"""
    key = model_name.strip()
    cached = _MODEL_CACHE.get(key)
    if cached is not None:
        return cached
    with _MODEL_CACHE_LOCK:
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached

        def _load() -> Any:
            from sentence_transformers import SentenceTransformer

            return SentenceTransformer(
                key,
                device="cpu",
                model_kwargs={"low_cpu_mem_usage": True},
            )

        model = run_on_embed_thread(_load)
        _MODEL_CACHE[key] = model
        return model


_DEFAULT_ENCODE_BATCH_SIZE = 4


def _supports_batch_size(encode_fn: Any) -> bool:
    try:
        sig = inspect.signature(encode_fn)
    except (TypeError, ValueError):
        return False
    return "batch_size" in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )


def encode_on_embed_thread(
    embed_model: Any,
    texts_or_query: Any,
    normalize_embeddings: bool = True,
) -> Any:
    """在专用单线程上串行执行 embed_model.encode(...)（小批次控内存）。"""
    if isinstance(texts_or_query, list) and _supports_batch_size(embed_model.encode):
        return run_on_embed_thread(
            embed_model.encode,
            texts_or_query,
            batch_size=_DEFAULT_ENCODE_BATCH_SIZE,
            normalize_embeddings=normalize_embeddings,
        )
    return run_on_embed_thread(
        embed_model.encode,
        texts_or_query,
        normalize_embeddings=normalize_embeddings,
    )
