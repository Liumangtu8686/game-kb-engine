"""核心路径、检索预设与算法常量集中定义（零魔法数）。"""
from __future__ import annotations

from pathlib import Path
import re

BASE_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = BASE_DIR / "data"
PARENTS_PATH = BASE_DIR / "parents.json"
ROOT_MANIFEST_PATH = BASE_DIR / "index_manifest.json"
LEGACY_CHROMA_DIR = BASE_DIR / "chroma_db"
INDICES_ROOT = BASE_DIR / "chroma_indices"

COLLECTION_NAME = "docs"
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
PRODUCTION_EMBEDDING_MODEL = "BAAI/bge-m3"
DEFAULT_LOCAL_RERANK_MODEL = "BAAI/bge-reranker-base"
PRODUCTION_API_RERANK_MODEL = "BAAI/bge-reranker-v2-m3"
DEFAULT_RERANK_MODE = "local"
API_RERANK_MODE = "api"
DEFAULT_RERANK_PROVIDER = "siliconflow"
DEFAULT_EXPAND_MODE = "auto"

# 兼容旧基线配置的默认参数
DEFAULT_DENSE_TOP_N = 20
DEFAULT_BM25_TOP_N = 20
DEFAULT_BM25_K1 = 1.5
DEFAULT_BM25_B = 0.75
DEFAULT_RRF_K = 60
DEFAULT_DENSE_WEIGHT = 1.0
DEFAULT_BM25_WEIGHT = 1.0
DEFAULT_RERANK_TOP_N = 15
DEFAULT_TOP_K = 5
DEFAULT_MIN_SCORE = 0.0
DEFAULT_MAX_CHUNKS_PER_DOC = 0

# 冻结的生产级检索与拒答阈值
PRODUCTION_DENSE_TOP_N = 15
PRODUCTION_BM25_TOP_N = 20
PRODUCTION_RRF_K = 60
PRODUCTION_RERANK_TOP_N = 15
PRODUCTION_MIN_SCORE = 0.03
PRODUCTION_MAX_CHUNKS_PER_DOC = 2
PRODUCTION_TOP_K = 5
PRODUCTION_REFUSAL_TOP1_THRESHOLD = 0.30

# BM25 分词与词典常量
GAME_DICT_TERM_FREQ = 10000
DOC_STEM_TERM_FREQ = 5000
DOC_STEM_MIN_LEN = 2
DOC_STEM_MAX_LEN = 12
BM25_CACHE_KEY_DECIMALS = 3
TOKEN_VALID_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9_]+$")

# 向量写入、进度条与展开预算常量
CHROMA_ADD_BATCH_SIZE = 1000
PROGRESS_TOTAL = 100
PROGRESS_SCAN = 10
PROGRESS_LOAD_FULL = 20
PROGRESS_LOAD_INC = 25
PROGRESS_ENCODE_FULL = 40
PROGRESS_ENCODE_INC = 50
PROGRESS_WRITE_FULL = 82
PROGRESS_WRITE_INC = 85

DEFAULT_EXPAND_BUDGET = 8000
DOC_EXPAND_BUDGET_MULTIPLIER = 2
DOC_EXPAND_MIN_BUDGET = 16000
SAME_PARENT_EXPAND_THRESHOLD = 3
GLOBAL_EXPAND_WORDS = ("完整", "整体", "有哪些", "流程", "怎么运转", "全部", "介绍一下")
DOC_EXPAND_WORDS = ("整篇", "整套", "整个系统", "完整系统", "全部设计")

# 线上 Rerank API、诊断与格式化精度常量
DEFAULT_RERANK_API_TIMEOUT_SEC = 30.0
MIN_RERANK_API_TIMEOUT_SEC = 3.0
HTTP_ERR_SNIPPET_LEN = 260
FALLBACK_SCORE_OFFSET = 1.0
MS_PER_SECOND = 1000.0
SCORE_DECIMALS = 4
NORM_DECIMALS = 5
PCT_DECIMALS = 2
LATENCY_DECIMALS = 1
PCT_SCALE = 100.0

VECTOR_NORM_EPSILON = 1e-12
VECTOR_NORM_TOLERANCE = 1e-2
REENCODE_CONSISTENCY_THRESHOLD = 0.999
DIAG_REENCODE_VERIFY_LIMIT = 15
DIAG_TOP_SHOW_MIN = 10
DIAG_TEXT_PREVIEW_LEN = 260
DIAG_TOP_PREVIEW_LEN = 140
LOCALHOST_PREFIXES = ("http://127.0.0.1", "http://localhost")

EMBEDDING_PRESETS: list[dict] = [
    {
        "id": "BAAI/bge-small-zh-v1.5",
        "label": "bge-small-zh-v1.5（512 token | 512维 | 轻量基线）",
        "max_tokens": 512,
        "dim": 512,
        "note": "当前默认基线，CPU 推理快，但超长段落会被截断",
    },
    {
        "id": "BAAI/bge-base-zh-v1.5",
        "label": "bge-base-zh-v1.5（512 token | 768维 | 均衡中文）",
        "max_tokens": 512,
        "dim": 768,
        "note": "中文语义表达优于 small，CPU 开销适中",
    },
    {
        "id": "BAAI/bge-large-zh-v1.5",
        "label": "bge-large-zh-v1.5（512 token | 1024维 | 高精度中文）",
        "max_tokens": 512,
        "dim": 1024,
        "note": "中文召回精度高，适合验证模型容量提升收益",
    },
    {
        "id": "BAAI/bge-m3",
        "label": "bge-m3（8192 token | 1024维 | 长文本+中英混合推荐）",
        "max_tokens": 8192,
        "dim": 1024,
        "note": "支持 8192 token 超长输入，适合表格/长章节及中英字段名混排",
    },
    {
        "id": "Qwen/Qwen3-Embedding-0.6B",
        "label": "Qwen3-Embedding-0.6B（32K token | 1024维 | 长文新秀）",
        "max_tokens": 32768,
        "dim": 1024,
        "note": "支持 32K 上下文，中文和代码/策划文档理解能力强",
    },
]

RERANK_PRESETS: list[dict] = [
    {
        "id": "BAAI/bge-reranker-base",
        "label": "bge-reranker-base（512 token | CPU 友好轻量精排）",
        "max_tokens": 512,
    },
    {
        "id": "BAAI/bge-reranker-v2-m3",
        "label": "bge-reranker-v2-m3（8192 token | 长文本高精度精排）",
        "max_tokens": 8192,
    },
    {
        "id": "BAAI/bge-reranker-large",
        "label": "bge-reranker-large（512 token | 中文高精度精排）",
        "max_tokens": 512,
    },
]

RERANK_API_PROVIDERS: list[dict] = [
    {
        "id": "siliconflow",
        "label": "硅基流动 SiliconFlow（推荐 | 兼容 /v1/rerank）",
        "default_url": "https://api.siliconflow.cn/v1/rerank",
        "default_model": "BAAI/bge-reranker-v2-m3",
        "env_key": "SILICONFLOW_API_KEY",
        "protocol": "standard",
        "note": "支持 BAAI/bge-reranker-v2-m3、netease-youdao/bce-reranker-base_v1 等模型",
    },
    {
        "id": "jina",
        "label": "Jina AI Rerank（多语言长文本）",
        "default_url": "https://api.jina.ai/v1/rerank",
        "default_model": "jina-reranker-v2-base-multilingual",
        "env_key": "JINA_API_KEY",
        "protocol": "standard",
        "note": "标准 Jina /v1/rerank 协议",
    },
    {
        "id": "cohere",
        "label": "Cohere Rerank v2",
        "default_url": "https://api.cohere.com/v2/rerank",
        "default_model": "rerank-v3.5",
        "env_key": "COHERE_API_KEY",
        "protocol": "standard",
        "note": "标准 Cohere v2/rerank 协议",
    },
    {
        "id": "dashscope",
        "label": "阿里云百炼 DashScope（gte-rerank）",
        "default_url": "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
        "default_model": "gte-rerank-v2",
        "env_key": "DASHSCOPE_API_KEY",
        "protocol": "dashscope",
        "note": "使用 DashScope input/parameters 协议",
    },
    {
        "id": "custom",
        "label": "自定义兼容 API（vLLM / TEI / Xinference / One-API）",
        "default_url": "http://127.0.0.1:8000/v1/rerank",
        "default_model": "BAAI/bge-reranker-v2-m3",
        "env_key": "RERANK_API_KEY",
        "protocol": "standard",
        "note": "支持标准 /v1/rerank 或 HuggingFace TEI 返回格式",
    },
]

RERANK_PROVIDER_MAP: dict[str, dict] = {p["id"]: p for p in RERANK_API_PROVIDERS}

# 引擎层保持零项目专属词典耦合；各项目专有术语通过 Project Pack glossary.yaml 注入 BM25Engine。
GAME_DOMAIN_TERMS: tuple[str, ...] = ()
