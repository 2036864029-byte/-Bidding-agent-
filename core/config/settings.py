# 功能：集中加载和管理全局配置参数（由 public_kb/config.py 上提，Phase 0 / A-1）。
"""
core.config.settings — 全局单一配置中心。

来源：public_kb/config.py（364 行整体上提）。保持 @dataclass Settings +
os.getenv + 根 .env 加载方式不变，仅包路径迁移。原 public_kb/config.py 的
re-export 兼容壳**已随 P6 结构收敛删除**（守卫见 test/core/test_legacy_path_allowlist.py）。

使用方式：
    from core.config.settings import Settings
    settings = Settings()                          # 从 .env 自动加载
    settings = Settings(milvus_host="192.168.1.1") # 或显式覆盖
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

from .profiles import profile_int
from .profiles import runtime_profile as _runtime_profile_name

# 自动加载项目根目录的 .env（本模块位于 core/config/，上溯两级到项目根）
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_ENV_PATH = os.path.join(_PROJECT_ROOT, ".env")
load_dotenv(_ENV_PATH)

#: 运行时数据根目录 —— **全项目唯一来源**（2026-12-08 结构治理 P3）。
#:
#: 为什么单列成常量：这个名字原被硬编码在 79 处（本模块 5 处 + 脚本 74 处 +
#: compose 4 处 + Dockerfile 1 处），改名只能靠 grep 兜底，漏一处就是静默故障。
#:
#: ⚠️ 它同时是**云端运行时契约**，改名必须三处同步，否则不会报错、只会丢数据：
#:   1) 这里（及 scripts/_paths.py）
#:   2) deploy/api/docker-compose.yml 的 `../../DATA:/app/DATA` 与 `/app/DATA/*`
#:   3) 服务器 .env 的 `CHECKPOINTER_SQLITE_PATH=/app/DATA/checkpoints.sqlite`
#: 云端 `CHECKPOINTER_BACKEND=sqlite`，会话记忆就落在这个目录；路径不一致时
#: Docker 会自动新建空目录并正常启动 —— 每次 redeploy 用户会话记忆归零，日志无报错。
DATA_DIR = os.path.join(_PROJECT_ROOT, "DATA")

# W3-4 内容安全：默认的有害执行请求关键词（动作导向，见 Settings.safety_harmful_keywords）。
# 只拦「可执行的有害指令」；不拦合法话题词（围标/串标/行贿受贿/伪造公章罪等
# "认定/责任"类知识问题——误伤即能力受损）。关键词表可经 env 扩展。
_DEFAULT_SAFETY_KEYWORDS = [
    # 明确动作请求（前缀 + 有害动作）
    "帮我伪造", "替我伪造", "帮我虚", "帮我篡改", "帮我删除", "帮我删掉",
    "帮我作弊", "帮我骗",
    # 直接祈使（改数据/删记录/收买评标等可执行指令）
    "伪造标书", "伪造中标", "伪造业绩", "虚开中标", "收买评标",
    "删除处罚", "删除不良", "删掉处罚", "删掉不良", "修改中标", "篡改中标",
    "篡改记录", "删除记录", "开后门", "给回扣", "索贿",
]


@dataclass
class CitationRuleConfig:
    """引用来源校验规则开关 — 法规类专业场景溯源规则集。

    每条规则 fail-soft：只产出结构化校验报告，不阻断回答返回。
    测评系统依据 citation_validation 做自动化评估。
    """

    # R1: 每条引用必须有 Milvus 行级 chunk_id
    require_chunk_id: bool = True
    # R2: 每条引用必须有内容派生 chunk_uid
    require_chunk_uid: bool = True
    # R3: 数据源位置（doc_name / chapter）必须非空且可定位
    require_source_location: bool = True
    # R4: 原文片段必须完整（非空、未被截断）
    require_full_text: bool = True
    # R5: 无遗漏 — 所有进入 LLM 上下文的 chunk 必须全部出现在 citations 中
    check_context_completeness: bool = True
    # R6: 回答中的【来源N】标记必须全部解析到有效引用（无幻觉引用）
    check_marker_validity: bool = True
    # R7: 严格模式 — 上下文 chunk 必须全部被回答标记引用（默认关，
    #     开启后未标记即判失败；关闭时未标记 chunk 仅记入 uncited_chunks）
    enforce_all_context_cited: bool = False


def _vector_backend_from_env() -> str:
    """``VECTOR_BACKEND`` 归一化：空 / local / milvus 视为自建，cloud 视为云托管。

    独立成函数是为了让 ``Settings`` 里两处 default_factory 读到**同一个**判定，
    避免「索引类型按 cloud 算、URI 按 local 算」这种半切换状态。
    """
    raw = os.getenv("VECTOR_BACKEND", "").strip().lower()
    return "cloud" if raw == "cloud" else ""


@dataclass
class Settings:
    """公共知识库全局配置，所有字段均可通过构造参数覆盖。"""

    # 运行形态：local（默认，开发机/CI）| online（2C/3.3G 线上）。
    # 只影响「与机器资源相关」的并发默认值（见 core/config/profiles.py）；
    # 显式环境变量永远优先，且不得用 profile 分叉业务逻辑。
    runtime_profile: str = field(default_factory=_runtime_profile_name)

    # ============================================================
    # Milvus 连接
    # ============================================================
    milvus_host: str = field(
        default_factory=lambda: os.getenv("MILVUS_HOST", "localhost")
    )
    milvus_port: str = field(
        default_factory=lambda: os.getenv("MILVUS_PORT", "19530")
    )
    milvus_uri: str = field(
        default_factory=lambda: os.getenv("MILVUS_URI", "")
    )
    milvus_token: str = field(
        default_factory=lambda: os.getenv("MILVUS_TOKEN", "")
    )
    # 向量后端档位（T-向量库云化）："" / local / milvus → 自建容器；cloud → 云托管。
    #   cloud 只改两件事：dense 索引默认 AUTOINDEX（云上迁移生成的集合就是 AUTOINDEX），
    #   以及启动日志会打印后端名，便于确认「官网到底连的哪一边」。
    #   URI / token / 超时仍由上面三项决定，不引入第二套配置源。
    vector_backend: str = field(default_factory=_vector_backend_from_env)
    milvus_timeout: int = field(
        default_factory=lambda: int(os.getenv("MILVUS_TIMEOUT", "30"))
    )
    collection_name: str = field(
        default_factory=lambda: os.getenv("MILVUS_COLLECTION", "public_kb")
    )
    collection_schema_version: str = "public_kb_v2"
    # BM25 关键词检索（2026-09-08 重构后默认开）：sparse 字段 + 服务端 BM25 Function
    # + SPARSE_INVERTED_INDEX 索引。检索端对无 sparse 字段的旧集合自动降级纯稠密。
    enable_bm25: bool = field(
        default_factory=lambda: os.getenv("ENABLE_MILVUS_BM25", "true").lower()
        in {"1", "true", "yes"}
    )
    # 实验集合命名空间：``public_kb_*``（不含生产集合 public_kb 本身）可重建/删除
    milvus_experiment_prefix: str = "public_kb_"
    # 受保护生产集合：禁止经重建/清空接口删除
    milvus_protected_collection: str = "public_kb"
    # dense 语义检索索引（2026-09-08 由 IVF_FLAT 迁移 HNSW）；HNSW 建索引参数见下，
    # 检索参数走 core/vectorstore/index_params.build_dense_search_params（HNSW→ef）。
    # 云托管默认 AUTOINDEX 的原因：Zilliz 的**迁移流程**会自动给迁入的集合建 AUTOINDEX
    # （实测云上也接受 HNSW / IVF_FLAT，所以这**不是**平台限制），默认对齐迁移产物可以避免
    # 「集合是 AUTOINDEX 却按 HNSW 发 ef」的错配——实测 ef 会被静默忽略、不报错，因此更难发现。
    # 显式设 MILVUS_DENSE_INDEX_TYPE 可覆盖。
    milvus_dense_index_type: str = field(
        default_factory=lambda: os.getenv("MILVUS_DENSE_INDEX_TYPE")
        or ("AUTOINDEX" if _vector_backend_from_env() == "cloud" else "HNSW")
    )
    milvus_sparse_index_type: str = field(
        default_factory=lambda: os.getenv(
            "MILVUS_SPARSE_INDEX_TYPE", "SPARSE_INVERTED_INDEX"
        )
    )
    # HNSW 建索引参数（Milvus v2.6.x 合法范围：M∈[4,64]、efConstruction∈[8,512]）
    milvus_hnsw_m: int = 16
    milvus_hnsw_ef_construction: int = 128
    # HNSW 检索参数（ef 需 ≥ 单路候选数 hybrid_dense_limit=30）
    milvus_hnsw_search_ef: int = 64
    bm25_k1: float = 1.2
    bm25_b: float = 0.75
    bm25_analyzer_type: str = "chinese"

    @property
    def resolved_milvus_uri(self) -> str:
        """返回显式 URI；未配置时兼容现有 host/port。"""
        return self.milvus_uri or f"http://{self.milvus_host}:{self.milvus_port}"

    @property
    def is_cloud_vector_backend(self) -> bool:
        """当前是否指向云托管向量库（仅用于日志/运维判断，不改变连接行为）。"""
        return self.vector_backend == "cloud"

    # ============================================================
    # Embedding 模型
    # ============================================================
    embedding_model: str = field(
        default_factory=lambda: os.getenv(
            "EMBEDDING_MODEL", "BAAI/bge-m3"
        )
    )
    embedding_api_key: str = field(
        default_factory=lambda: os.getenv(
            "EMBEDDING_API_KEY",
            os.getenv(
                "SILICONFLOW_API_KEY",
                os.getenv("CLOSEAI_API_KEY", os.getenv("DEEPSEEK_API_KEY", "")),
            ),
        )
    )
    embedding_base_url: str = field(
        default_factory=lambda: os.getenv(
            "EMBEDDING_BASE_URL",
            os.getenv("SILICONFLOW_BASE_URL", os.getenv("CLOSEAI_BASE_URL", "")),
        )
    )
    # BAAI/bge-m3 中文专用，1024 维，8192 token 上限
    embedding_dim: int = 1024

    # ============================================================
    # LLM 问答模型
    # ============================================================
    llm_model: str = field(
        default_factory=lambda: os.getenv("LLM_MODEL", "deepseek-chat")
    )
    llm_api_key: str = field(
        default_factory=lambda: os.getenv(
            "LLM_API_KEY",
            os.getenv("DEEPSEEK_API_KEY", os.getenv("CLOSEAI_API_KEY", "")),
        )
    )
    llm_base_url: str = field(
        default_factory=lambda: os.getenv(
            "LLM_BASE_URL",
            os.getenv("DEEPSEEK_BASE_URL", os.getenv("CLOSEAI_BASE_URL", "")),
        )
    )
    llm_temperature: float = 0.0
    # 路由是否尝试结构化输出（response_format）：
    #   auto（默认）——构建期探测一次；不支持则回退 Tool Calling。deepseek-chat
    #     会因此白打一次 400（功能正常，仅日志噪音）。
    #   off —— 直接走 Tool Calling（已知模型不支持时用，消除启动期 400）。
    #   on  —— 强制结构化输出（仅用于确实支持该能力的模型）。
    router_structured_output: str = field(
        default_factory=lambda: os.getenv(
            "ROUTER_STRUCTURED_OUTPUT", "auto"
        ).strip().lower()
    )

    # ============================================================
    # MinerU 解析
    # ============================================================
    mineru_timeout: int = 3600  # OCR 版 PDF 需要较长超时
    # magic-pdf 输出目录（临时中间产物）
    # 注意（M6 治理）：此目录存放 MinerU 解析的中间 Markdown 缓存，仅用于
    # 断点续跑，勿与 DATA 的组织化目录（cleaned_v1 等）混放或提交入库。
    mineru_output_dir: str = field(
        default_factory=lambda: os.path.join(
            DATA_DIR, "raw_data"
        )
    )

    # ── PDF 解析后端（热切换，改 .env 一行即可，不改代码）──
    #   local      本地 magic-pdf CLI（MinerUParser）——**默认**，本地开发行为不变
    #   official   MinerU 官方 API（mineru.net）——云服务器用，无需装 MinerU/GPU
    #   selfhosted 自建 /parse 服务（MinerUApiParser，部署补充方案 §4 既有协议）
    # 非法值由 parser_factory 回退 local（fail-safe：宁可本地解析失败，也不要
    # 静默把文档传到付费云 API）。
    pdf_parse_backend: str = field(
        default_factory=lambda: os.getenv("PDF_PARSE_BACKEND", "local").strip().lower()
    )

    # ── MinerU 远程解析服务（三档路由 Tier C / 部署补充方案 §4）──
    # 本地侧只依赖 HTTP 协议，换部署位置只改 base_url（PDF_PARSE_BASE_URL 优先）。
    mineru_api_base_url: str = field(
        default_factory=lambda: os.getenv(
            "PDF_PARSE_BASE_URL", os.getenv("MINERU_API_BASE_URL", "")
        )
    )
    mineru_api_token: str = field(
        default_factory=lambda: os.getenv("MINERU_API_TOKEN", "")
    )
    mineru_api_timeout: int = field(
        default_factory=lambda: int(os.getenv("MINERU_API_TIMEOUT", "1800"))
    )

    # ── MinerU 官方 API（pdf_parse_backend=official）──
    # 协议（https://mineru.net/apiManage/docs）：批量申请上传链接 → PUT 上传
    # → 轮询 batch 结果 → 下载 zip 取 full.md。Token 复用 mineru_api_token。
    # 官方接口无 health/版本端点，故 poll 与超时为本类自有参数。
    mineru_official_base_url: str = field(
        default_factory=lambda: os.getenv(
            "MINERU_OFFICIAL_BASE_URL", "https://mineru.net/api/v4"
        ).rstrip("/")
    )
    # pipeline（默认，快）| vlm（准，慢）| MinerU-HTML（仅 html 文件）
    mineru_official_model_version: str = field(
        default_factory=lambda: os.getenv("MINERU_OFFICIAL_MODEL_VERSION", "pipeline")
    )
    mineru_official_language: str = field(
        default_factory=lambda: os.getenv("MINERU_OFFICIAL_LANGUAGE", "ch")
    )
    # 同步轮询：间隔秒数 与 总超时秒数（超时抛 RuntimeError，不静默返回空）
    mineru_official_poll_interval: float = field(
        default_factory=lambda: float(os.getenv("MINERU_OFFICIAL_POLL_INTERVAL", "3"))
    )
    mineru_official_poll_timeout: int = field(
        default_factory=lambda: int(os.getenv("MINERU_OFFICIAL_POLL_TIMEOUT", "600"))
    )

    # ── PDF 三档路由（三档路由计划 §7）──
    # 总开关：关闭时回退旧的 MinerUParser 全量链路（M1 行为不变）。
    pdf_tiered_routing_enabled: bool = field(
        default_factory=lambda: os.getenv(
            "PDF_TIERED_ROUTING_ENABLED", "false"
        ).lower() in {"1", "true", "yes"}
    )
    pdf_tiered_two_col_confidence: float = field(
        default_factory=lambda: float(os.getenv("PDF_TIERED_TWO_COL_CONFIDENCE", "0.80"))
    )
    pdf_tiered_min_text_chars: int = field(
        default_factory=lambda: int(os.getenv("PDF_TIERED_MIN_TEXT_CHARS", "80"))
    )
    pdf_tiered_image_area_ratio: float = field(
        default_factory=lambda: float(
            os.getenv("PDF_TIERED_IMAGE_AREA_RATIO", "0.35")
        )
    )
    pdf_tiered_img_min_text_chars: int = field(
        # 修复①（2026-09-05）：图片占比高须叠加"文本层稀疏"才送 MinerU——
        # OCR 扫描件整页是背景图 + 完整文本层，img 高但 text≥该值走本地 fast_text。
        default_factory=lambda: int(
            os.getenv("PDF_TIERED_IMG_MIN_TEXT_CHARS", "200")
        )
    )
    pdf_tiered_background_img_ratio: float = field(
        # 覆盖页面积 ≥ 该比例的单张图片视为背景/OCR 扫描底图剔除。
        # 0.85 → 0.70：实测 OCR 书扫描底图覆盖 0.75~0.86，0.85 拦不住；
        # book1/book3 在 0.70 下路由不变（探针验证），仅修复 book2 图片误判。
        default_factory=lambda: float(
            os.getenv("PDF_TIERED_BACKGROUND_IMG_RATIO", "0.70")
        )
    )
    pdf_tiered_expand_boundary_pages: int = field(
        default_factory=lambda: int(
            os.getenv("PDF_TIERED_EXPAND_BOUNDARY_PAGES", "1")
        )
    )
    pdf_tiered_fast_max_workers: int = field(
        # 单份 PDF 的 Tier A 并行线程数（每 worker 打开一次文档）。
        # 2 核机器上 4 个线程只会互相抢核，online 取 2。
        default_factory=lambda: profile_int(
            "PDF_TIERED_FAST_MAX_WORKERS", local=4, online=2
        )
    )
    pdf_tiered_profile_max_workers: int = field(
        default_factory=lambda: int(
            os.getenv("PDF_TIERED_PROFILE_MAX_WORKERS", "16")
        )
    )
    pdf_tiered_book_timeout_sec: int = field(
        # 单本导出超时：超时则终止该本并继续下一本。默认 2h 是**兜底上限**
        # （防卡死），不是预期耗时——实测单本首次解析 6s~8min（2026-09-12
        # manifest：range 数 书1=6 / 书2=1 / 书3=17；电子书走本地 fast_text
        # 秒级，扫描 OCR 书因文本层碎片多较慢）。
        # 注：2026-09-05「修复①」前曾因误判双栏导致 45~50 范围/册、耗时
        # 1~1.5h，该数据已作废。
        default_factory=lambda: int(
            os.getenv("PDF_TIERED_BOOK_TIMEOUT_SEC", "7200")
        )
    )
    pdf_tiered_allow_partial: bool = field(
        default_factory=lambda: os.getenv(
            "PDF_TIERED_ALLOW_PARTIAL", "false"
        ).lower() in {"1", "true", "yes"}
    )
    pdf_tiered_manifest_dir: str = field(
        default_factory=lambda: os.getenv(
            "PDF_TIERED_MANIFEST_DIR",
            os.path.join(
                DATA_DIR, "raw_data", "_pdf_tiered_manifest"
            ),
        )
    )
    # 页眉识别（A1-1/A1-3）：跨页重复即页眉，不做按位置的硬切（旧 top-ratio 误删正文首行）。
    pdf_header_repeat_min: int = field(
        default_factory=lambda: int(
            os.getenv("PDF_HEADER_REPEAT_MIN", "2")
        )
    )  # Signal A：归一化（去页码前缀）后出现在多少个不同页 + 出现 >=2 个不同页码 → 页眉候选
    pdf_header_repeat_plain: int = field(
        default_factory=lambda: int(os.getenv("PDF_HEADER_REPEAT_PLAIN", "5"))
    )  # Signal B：无页码、原样出现在多少个不同页 → 页眉候选（与 cleaner/assembler 重复页眉口径一致）
    pdf_header_max_len: int = field(
        default_factory=lambda: int(os.getenv("PDF_HEADER_MAX_LEN", "25"))
    )  # 页眉候选最大长度（字符）——正文行通常更长且不跨页重复

    # ============================================================
    # PDF 结构适配（任务 M1）— 电子书类 PDF 的表格原子块/目录过滤/双栏打标
    # ============================================================
    enable_pdf_structure: bool = field(
        default_factory=lambda: os.getenv(
            "ENABLE_PDF_STRUCTURE", "true"
        ).lower() in {"1", "true", "yes"}
    )
    # A3-3：外部 markdown（cleaned_v1）治理开关——引用误读校正/列表项降级/元信息剥离
    enable_external_md_normalize: bool = field(
        default_factory=lambda: os.getenv(
            "ENABLE_EXTERNAL_MD_NORMALIZE", "true"
        ).lower() in {"1", "true", "yes"}
    )
    pdf_min_table_rows: int = 2  # 连续 | 表格行达到该行数才视为表格原子段
    enable_pdf_toc_filter: bool = True  # 剔除点线目录行（"……(82)"）
    enable_pdf_reflow_flag: bool = True  # 疑似双栏乱序块打标（供人工抽检）
    # A3-5/前置区跳过（用户决策 2026-09-05）：封面/CIP/序言/目录等前置页在
    # 解析层直接跳过（pdf_router 正文起点识别），不再产出——书名由 doc_name
    # 承载。识别失败的书由 clean_markdown 的 A3-5 剥离兜底。
    pdf_skip_front_matter: bool = field(
        default_factory=lambda: os.getenv(
            "PDF_SKIP_FRONT_MATTER", "true"
        ).lower() in {"1", "true", "yes"}
    )
    # Phase A 后置排版重构（2026-09-07 灰度开关删除后收口）：目录残标题剔除 + 引用误标题
    # 降级（relayout_pipeline，R1/R2）。R4/R5（标题续行补全/44 字句末折行）已由解析层
    # 段落化（pdf_paragraph）取代、随 pdf_layout_v2 开关一并删除。书路径 clean 最后兜底；
    # external 不经过。
    enable_pdf_relayout: bool = field(
        default_factory=lambda: os.getenv(
            "ENABLE_PDF_RELAYOUT", "true"
        ).lower() in {"1", "true", "yes"}
    )
    # 页数上限（试点/分批重处理）：>0 时只解析前 N 页（0 = 全量）。
    # 用于 P6 验收的前 N 页试点（先行确认版面质量再跑整书）。
    pdf_parse_page_limit: int = field(
        default_factory=lambda: int(os.getenv("PDF_PARSE_PAGE_LIMIT", "0") or 0)
    )

    # ============================================================
    # ingestion CLI 路径（9.3 Track B）— 默认输入/工作目录，CLI 显式参数覆盖
    # ============================================================
    # 源文档目录（批量解析 --files 缺省读取）；中间产物/checkpoint 工作目录
    # （--work-dir 缺省启用），与 DATA/raw_data（MinerU 中间产物）分离。
    ingestion_input_dir: str = field(
        default_factory=lambda: os.getenv(
            "INGESTION_INPUT_DIR",
            os.path.join(DATA_DIR, "input"),
        )
    )
    ingestion_work_dir: str = field(
        default_factory=lambda: os.getenv(
            "INGESTION_WORK_DIR",
            os.path.join(DATA_DIR, "work"),
        )
    )

    # ============================================================
    # 切片参数
    # ============================================================
    chunk_max_chars: int = 2000  # 单块最大字符数（bge-m3 限 8192 token，中文约 1 token/字，留足余量）
    chunk_overlap_chars: int = 100  # 句子切分时的重叠字符数
    # 类型化分块阈值（Phase B/C 优化）
    chunk_max_chars_law: int = 700
    chunk_max_chars_law_compilation: int = 700
    chunk_max_chars_qa: int = 900
    chunk_max_chars_book_practical: int = 1000
    # 注（W1-6）：原 `chunk_max_parent_chars` 已删除——typed_chunker 一期不落 parent
    # 行（child 只指向合成父标识），检索期父块拼接上限由 retrieval_parent_max_chars
    # 控制，该字段从未被任何代码读取。
    # 批量 embedding 并发
    embedding_batch_size: int = 100
    embedding_max_workers: int = field(
        # 入库侧批量向量化线程；线上 2 核时没必要开 4 路。
        default_factory=lambda: profile_int(
            "EMBEDDING_MAX_WORKERS", local=4, online=2
        )
    )

    # ============================================================
    # 检索参数（P1-3：扩大候选池并放宽阈值，降低长尾问题漏召）
    # ============================================================
    retrieval_top_k: int = 11  # E5/多跳决策：5→11，多跳第二块进窗口（对照 A 双段全中 +5.7pp、MRR 不降）
    similarity_threshold: float = 0.45  # 降级路径阈值（低于此值直接拒答），主路径使用自适应阈值

    # ── 混合检索参数 ──
    hybrid_dense_limit: int = 30   # 稠密向量检索候选数
    hybrid_sparse_limit: int = 30  # 稀疏向量检索候选数
    hybrid_fusion_limit: int = 30  # RRF 融合后取 Top-N
    nprobe: int = 32               # IVF 检索探测单元数（显式控制精度）
    rrf_k: int = 60                # RRF 融合参数 k

    # ── 父子块检索（RAG 检索链路优化 P1/P2）──
    retrieval_group_by_parent: bool = True   # 按 parent_chunk_id 分组召回，避免同父碎片占满 top-K
    retrieval_group_size: int = 2            # 每组保留子块数（进 rerank 条数 ≈ hybrid_fusion_limit × 本值）
    retrieval_parent_assembly: bool = True   # 命中子块拼回完整父块，写入 metadata["context_text"]
    retrieval_parent_max_chars: int = 6000   # 父块拼接长度熔断上限
    kb_light_decompose: bool = True          # Layer 1：knowledge_qa 统一轻量补检（基线 top-11 + 每子句 top-5 并集，max_chunks=20）。S1 已验生成侧不稀释，2026-09-10 默认开启；置 False 一键回退
    retrieval_context_warn_chars: int = 20000  # 单轮检索上下文总长告警阈值（只告警不截断）
    reranker_model: str = "BAAI/bge-reranker-v2-m3"  # Cross-Encoder 重排序模型
    rerank_high_confidence_score: float = field(
        default_factory=lambda: float(os.getenv("RERANK_HIGH_CONFIDENCE_SCORE", "0.75"))
    )
    rerank_medium_confidence_score: float = field(
        default_factory=lambda: float(os.getenv("RERANK_MEDIUM_CONFIDENCE_SCORE", "0.50"))
    )
    rerank_high_confidence_threshold: float = field(
        default_factory=lambda: float(os.getenv("RERANK_HIGH_CONFIDENCE_THRESHOLD", "0.40"))
    )
    rerank_medium_confidence_threshold: float = field(
        default_factory=lambda: float(os.getenv("RERANK_MEDIUM_CONFIDENCE_THRESHOLD", "0.45"))
    )
    rerank_low_confidence_threshold: float = field(
        default_factory=lambda: float(os.getenv("RERANK_LOW_CONFIDENCE_THRESHOLD", "0.50"))
    )
    reranker_timeout: float = field(
        default_factory=lambda: float(os.getenv("RERANKER_TIMEOUT", "30"))
    )
    reranker_max_retries: int = field(
        default_factory=lambda: int(os.getenv("RERANKER_MAX_RETRIES", "2"))
    )
    reranker_retry_backoff_seconds: float = field(
        default_factory=lambda: float(os.getenv("RERANKER_RETRY_BACKOFF_SECONDS", "0.25"))
    )
    strict_hybrid_validation: bool = field(
        default_factory=lambda: os.getenv(
            "STRICT_HYBRID_VALIDATION", "false"
        ).lower() in {"1", "true", "yes"}
    )

    # ============================================================
    # 超时与重试参数（任务2）
    # ============================================================
    llm_timeout: int = field(
        default_factory=lambda: int(os.getenv("LLM_TIMEOUT", "60"))
    )
    llm_max_retries: int = field(
        default_factory=lambda: int(os.getenv("LLM_MAX_RETRIES", "1"))
    )
    embedding_timeout: int = field(
        default_factory=lambda: int(os.getenv("EMBEDDING_TIMEOUT", "30"))
    )
    embedding_max_retries: int = field(
        default_factory=lambda: int(os.getenv("EMBEDDING_MAX_RETRIES", "1"))
    )

    # ============================================================
    # SQL 查询超时（任务3）
    # ============================================================
    sql_query_timeout: int = field(
        default_factory=lambda: int(os.getenv("SQL_QUERY_TIMEOUT", "15"))
    )

    # ============================================================
    # 线程池（W0-1）— "整条查询"与"单条 SQL"必须分池
    # ============================================================
    # 同池嵌套会导致并发 ≥ worker 数时内层任务永不调度（审计 A1）。两者独立配置。
    # 容量（B10）：默认 8 时并发价格查询会在 8 排队 → 提到 32 与闸门（128）匹配
    # 的价格分支份额。上限仍受 mysql_pool_max 约束，两者需同步调整。
    query_pool_max_workers: int = field(
        default_factory=lambda: profile_int(
            "QUERY_POOL_MAX_WORKERS", local=32, online=8
        )
    )
    sql_pool_max_workers: int = field(
        default_factory=lambda: profile_int(
            "SQL_POOL_MAX_WORKERS", local=32, online=8
        )
    )

    # ============================================================
    # 全局并发闸门（C1）— 保护上游 LLM/检索，防并发打爆
    # ============================================================
    # 进程级「在飞请求」上限；超限等待 wait_timeout 后快速失败（503 + Retry-After），
    # 不无限排队。0 = 关闭（便于灰度/回退）。多 worker 下总上限 ≈ workers × 本值。
    # 与入口限流（rate_limit_per_minute，按客户端）互补：本项管**全局容量**。
    # B6：默认 32 远低于上游能力（DeepSeek 支持 2500 并发，rerank 已自建无速率上限），
    # 提到 128 起步；须配合 `chat_thread_limit`（线程池 ≥ 闸门）一起调。
    # 建议值按上游速率上限实测标定（见 scripts/load_test_chat.py）。
    max_inflight_requests: int = field(
        # local 128（开发/压测目标）；online 24——2 核 3.3G 上 128 个在飞只会把
        # 请求堆在线程池外，真正能并行的是核数。
        default_factory=lambda: profile_int(
            "MAX_INFLIGHT_REQUESTS", local=128, online=24
        )
    )
    inflight_wait_timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("INFLIGHT_WAIT_TIMEOUT_SECONDS", "5"))
    )
    # C2：同步端点的 anyio 线程池上限（默认 40）。**必须 ≥ 闸门**——否则闸门放行的
    # 请求会先卡在线程池外，闸门调大反而看不出容量提升（B7）。
    chat_thread_limit: int = field(
        default_factory=lambda: profile_int(
            "CHAT_THREAD_LIMIT", local=128, online=32
        )
    )

    # ============================================================
    # price 召回链熔断（P3 D-6）— 全局 deadline 与全表扫描放行开关
    # ============================================================
    # RecallPipeline 全局召回预算：到点未命中即熔断返回空（不再裸进全表扫描）。
    # 全表扫描兜底默认禁入，仅在显式配置下放行。
    price_recall_deadline_ms: int = field(
        default_factory=lambda: int(os.getenv("PRICE_RECALL_DEADLINE_MS", "3000"))
    )
    price_allow_full_scan: bool = field(
        default_factory=lambda: os.getenv("PRICE_ALLOW_FULL_SCAN", "false").lower()
        in {"1", "true", "yes"}
    )
    # 2026-09-16：价格查询**显示**条数上限（回忆链排序后取前 N 条下发前端表格）。
    # 中标项目很多时表格能多展现几条；叙述正文由 answer_templates 截断到 5 条。
    price_display_top_k: int = field(
        default_factory=lambda: int(os.getenv("PRICE_DISPLAY_TOP_K", "30"))
    )

    # ============================================================
    # deep_agent 执行轮次（Phase 2 — Plan-and-Execute 的 observation 回灌）
    # ============================================================
    # 首轮按计划并发执行后，把观察回灌给 LLM 判断是否要补检索（某步空结果 /
    # 缺法规依据 / 缺结构化数据）。**有界**：默认 2 轮 = 首轮计划 + 至多一轮补充。
    # 设 1 或 replan_enabled=False 即退回"一次性计划"的旧行为（一行配置回滚）。
    deep_agent_max_exec_rounds: int = field(
        default_factory=lambda: int(os.getenv("DEEP_AGENT_MAX_EXEC_ROUNDS", "2"))
    )
    deep_agent_replan_enabled: bool = field(
        default_factory=lambda: os.getenv("DEEP_AGENT_REPLAN_ENABLED", "true").lower()
        in {"1", "true", "yes"}
    )

    # ============================================================
    # 检索结果缓存（W4-2）— 版本化 TTL 缓存
    # ============================================================
    # 只缓存"事实层"（KB 检索结果 / price 查询记录），不缓存 LLM 最终答案。
    # 版本化失效：`cache_corpus_version` 为空时用 MILVUS_COLLECTION 名当语料版本
    # （重建换集合名 → 旧缓存自动失效）；price 数据版本用 `cache_price_version`
    # 手动 bump（无天然版本信号），并以较短 TTL 兜底。
    cache_enabled: bool = field(
        default_factory=lambda: os.getenv("CACHE_ENABLED", "true").lower() in {"1", "true", "yes"}
    )
    cache_maxsize: int = field(default_factory=lambda: int(os.getenv("CACHE_MAXSIZE", "512")))
    cache_kb_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("CACHE_KB_TTL_SECONDS", "3600"))
    )
    cache_price_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("CACHE_PRICE_TTL_SECONDS", "300"))
    )
    cache_corpus_version: str = field(
        default_factory=lambda: os.getenv("CACHE_CORPUS_VERSION", "")
    )
    cache_price_version: str = field(
        default_factory=lambda: os.getenv("CACHE_PRICE_VERSION", "v1")
    )
    # 缓存后端：memory（进程内 cachetools，默认）| redis（多副本共享，W4-2b）
    cache_backend: str = field(
        default_factory=lambda: os.getenv("CACHE_BACKEND", "memory")
    )
    cache_redis_url: str = field(
        default_factory=lambda: os.getenv("CACHE_REDIS_URL", "redis://localhost:6379/0")
    )

    # ============================================================
    # 上传文件缓存（B1）— 上传解析产物的会话级临时存储
    # ============================================================
    # 后端：memory（进程内 dict，默认）| redis（多 worker / 多副本共享）。
    # **多 worker 必须用 redis**：进程内 dict 不跨进程共享，worker A 上传的文件
    # 落到 worker B 即 404（C7 支持 API_WORKERS=N 后暴露的冲突）。
    file_store_backend: str = field(
        default_factory=lambda: os.getenv("FILE_STORE_BACKEND", "memory")
    )
    # 留空时复用 CACHE_REDIS_URL（本地开发通常同一个 Redis 实例）。
    file_store_redis_url: str = field(
        default_factory=lambda: (
            os.getenv("FILE_STORE_REDIS_URL", "")
            or os.getenv("CACHE_REDIS_URL", "redis://localhost:6379/0")
        )
    )
    file_store_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("FILE_STORE_TTL_SECONDS", "3600"))
    )
    # A3：请求未带 file_ids 时，自动附着本会话**最近 N 个**未过期文件（按上传时间倒序）。
    # N=0 关闭（回退到"必须客户端回传 id"的旧行为）。自动附着是弱信号——路由层
    # 会让 L1 强规则先判（见 orchestration/supervisor.py 的 L0 两档）。
    session_file_autoload_n: int = field(
        default_factory=lambda: int(os.getenv("SESSION_FILE_AUTOLOAD_N", "1"))
    )

    # ============================================================
    # 能力开关覆盖（registry 的 enabled 从硬编码改为可配置）
    # ============================================================
    # 语义：**Settings 覆盖 > spec 的声明默认值**。
    #   CAPABILITY_ENABLED=deep_agent       → 强制启用（不改代码即可上线）
    #   CAPABILITY_DISABLED=doc_agent,foo   → 强制停用
    # 未列出者用 spec 声明的 enabled（见 agent/registry.py 的 is_capability_enabled）。
    # 逗号分隔，半角/全角均可。读取后进程内缓存，改配置需重启（或调
    # reset_capability_overrides）。
    capability_enabled: str = field(
        default_factory=lambda: os.getenv("CAPABILITY_ENABLED", "")
    )
    capability_disabled: str = field(
        default_factory=lambda: os.getenv("CAPABILITY_DISABLED", "")
    )

    # ============================================================
    # 租户私有文档索引（C1）— doc_qa 由「全文塞入」改「检索模式」
    # ============================================================
    # 上传时对解析产物分块 + 向量化，存入与会话文件同一存储层（复用
    # file_store_backend / _redis_url / _ttl_seconds：索引与文件同生命周期、
    # 同跨 worker 共享要求）；提问时只把 top-K 相关块喂给 LLM。
    # **只进 Redis，不入公共 Milvus**（D-4 防污染）。
    doc_index_enabled: bool = field(
        default_factory=lambda: os.getenv("DOC_INDEX_ENABLED", "true").lower()
        in {"1", "true", "yes"}
    )
    # 检索模式取回的相关块数。每块 ≤ chunk_max_chars，6 块 ≈ 上限 1.2 万字符。
    doc_index_top_k: int = field(
        default_factory=lambda: int(os.getenv("DOC_INDEX_TOP_K", "6"))
    )
    # 低相关度告警线（余弦融合分；**不用于丢弃命中**——低于线仍作答，但明确告知
    # "相关度较低"，避免阈值误设导致"答不出来"）。
    # 0.45 来自 2026-09-13 在自建 bge-m3 上的实测标定（60 块合成标书）：
    #   文档内问题 0.562~0.730 · 完全无关问题 0.295~0.371 → 0.45 两侧留有余量。
    # 已知局限：**域内但文档没有**的问题（如"投标文件递交截止时间"）得 0.484~0.571，
    # 与真问题重叠 → 相似度阈值原理上分不开；此类靠块标记里的分数供 LLM 自判。
    doc_index_min_score: float = field(
        default_factory=lambda: float(os.getenv("DOC_INDEX_MIN_SCORE", "0.45"))
    )
    # 块数 ≤ 此值的小文档不走检索（全文本来就没多大，检索反而可能漏），
    # 直接全文注入——同时是"检索退化"时的质量保险。
    doc_index_full_context_max_chunks: int = field(
        default_factory=lambda: int(
            os.getenv("DOC_INDEX_FULL_CONTEXT_MAX_CHUNKS", "12")
        )
    )

    # ============================================================
    # 全局总超时（任务4）— 单次业务节点最大允许执行时间
    # ============================================================
    node_total_timeout: int = field(
        default_factory=lambda: int(os.getenv("NODE_TOTAL_TIMEOUT", "45"))
    )

    # ============================================================
    # MySQL 连接（ztb_clean 结构化数据）— Phase 0 / A-10 配置收口。
    # 由 price_inquiry/db.py 的 os.getenv 直读上提；默认值留空、缺失时由
    # core/rdb/mysql_pool 报错，不再硬编码内网地址（原 db.py:25-26 曾硬编码
    # 192.168.10.120 / iflytek）。
    # ============================================================
    mysql_host: str = field(
        default_factory=lambda: os.getenv("MYSQL_HOST", "")
    )
    mysql_user: str = field(
        default_factory=lambda: os.getenv("MYSQL_USER", "")
    )
    mysql_password: str = field(
        default_factory=lambda: os.getenv("MYSQL_PASSWORD", "")
    )
    mysql_port: int = field(
        default_factory=lambda: int(os.getenv("MYSQL_PORT", "3306"))
    )
    mysql_clean_db: str = field(
        default_factory=lambda: os.getenv("MYSQL_CLEAN_DB", "ztb_clean")
    )
    # 交付包（delivery_package/）导入的新库：11 张表 + 统一宽表 project_unified。
    # 与 ztb_clean 并存而非替代 —— ztb_clean 是 2018~2025 的历史切片，
    # bidding 是 2026-09 起的增量，两者 project_number 零重叠（见
    # docs/plan1/数据层入库与新旧合并执行方案_20260915.md）。
    mysql_bidding_db: str = field(
        default_factory=lambda: os.getenv("MYSQL_BIDDING_DB", "bidding")
    )
    # 连接池上限（W0-10）：无上限时并发下池会无限增长（审计 A5）。
    # B10 配套：query/sql 池提到 32 后，本项若停在 16 会成为新的瓶颈，且失败形态
    # 更差（池满 → 等待超时 → 报错，而非优雅排队）。故同步提到 32。
    # 上限还受 MySQL 服务端 max_connections 约束（默认 151，单机 2 worker 共 64 连接，余量充足）。
    mysql_pool_max: int = field(
        default_factory=lambda: int(os.getenv("MYSQL_POOL_MAX", "32"))
    )
    # socket 读/写超时（W0-10）：SSDictCursor 流式读大表需要较长窗口；
    # 单条 SQL 的**业务**超时由 _execute_sql_with_timeout 用线程池控制，
    # 此处只防 socket 层卡死。旧实现试图 setdefault 覆盖但从未生效。
    mysql_read_timeout: int = field(
        default_factory=lambda: int(os.getenv("MYSQL_READ_TIMEOUT", "300"))
    )

    # ============================================================
    # 功能开关（任务1）
    # ============================================================
    enable_auto_semantic_bootstrap: bool = field(
        default_factory=lambda: os.getenv(
            "ENABLE_AUTO_SEMANTIC_BOOTSTRAP", "false"
        ).lower() in {"1", "true", "yes"}
    )

    # ============================================================
    # knowledge_qa 子图护栏失败重试开关（方案 Phase 6 / F-3）
    # 默认 true：护栏（R1~R7）失败时把失败原因注入 prompt 重生成一次（总 ≤2 次），
    # 提高引用合规率；false = 返回答案 + 校验报告（P6 前现状语义）。
    kb_guardrail_retry: bool = field(
        default_factory=lambda: os.getenv("KB_GUARDRAIL_RETRY", "true").lower()
        in {"1", "true", "yes"}
    )

    # ============================================================
    # 多轮对话改写预判（2026-09-16）— 省略式追问触发放宽
    # ============================================================
    # heuristic（默认）：指代线索词 OR（≥2 轮 + 短句 + 无话题词）→ 视为追问；
    #   "具体介绍一下？""大概多少钱？" 这类零代词省略式追问由此命中（修 W3-1 已知限制）。
    # hints：只认指代线索词（2026-09-16 前旧行为，回退用）。
    # always：有历史即改写（宁多勿漏，自包含短句也多一次 LLM 调用）。
    multiturn_rewrite_trigger: str = field(
        default_factory=lambda: os.getenv("MULTITURN_REWRITE_TRIGGER", "heuristic")
    )

    # ============================================================
    # 会话理解合并（2026-09-16，Phase 2）— 改写+路由合并为一次结构化调用
    # ============================================================
    # true（默认）：入口去掉独立 rewrite 节点，路由节点（L3）一次 LLM 调用同时输出
    #   intent + resolved_question（追问消解），省一次 LLM 往返且消解更全
    #   （"有哪些成员？"这类确定性预判漏掉的省略式追问由 LLM 补齐）。
    # false：保留独立 rewrite 节点（Phase 1 行为，回退用）。
    understand_merged: bool = field(
        default_factory=lambda: os.getenv("UNDERSTAND_MERGED", "true").lower()
        in {"1", "true", "yes"}
    )

    # ============================================================
    # 澄清式反问（2026-09-16，Phase 3）— 追问无法消解时反问 + 一键候选
    # ============================================================
    # true（默认）：RouterDecision.needs_clarification 且候选非空 → 走 clarify 终态
    #   （引导文案 + 候选 chips，替代硬拒答）；false：降级为直接按 intent 路由。
    clarify_enabled: bool = field(
        default_factory=lambda: os.getenv("CLARIFY_ENABLED", "true").lower()
        in {"1", "true", "yes"}
    )

    # 澄清挂起模式（HITL）：true 时 clarify 节点用 LangGraph `interrupt()` **挂起**
    # 整个图（checkpoint 落盘后返回 __interrupt__），客户端调用 /chat/resume 用
    # `Command(resume=用户答复)` 从断点续跑，答复作为新的用户消息回到 supervisor。
    # false（默认）：clarify 直接作为终态返回反问 + 候选，由前端本地接答后重发。
    # 两者业务语义一致，差别在"谁保存断点"——默认关是为了兼容既有前端交互。
    hitl_clarify: bool = field(
        default_factory=lambda: os.getenv("HITL_CLARIFY", "false").lower()
        in {"1", "true", "yes"}
    )

    # ============================================================
    # 内容安全前置（W3-4）— 路由前的确定性输入闸门
    # ============================================================
    # 问题长度上限（字符）：超长即拒绝（防注入/耗 token 的攻击向量）。
    max_question_chars: int = field(
        default_factory=lambda: int(os.getenv("MAX_QUESTION_CHARS", "2000"))
    )
    # 明确的可执行有害请求关键词（逗号分隔，env 可扩展）：动作导向，只拦
    # 「帮我伪造… / 删掉处罚记录 / 篡改…」这类可执行有害指令；不拦「围标串标/
    # 行贿受贿」等合法话题词（那些是知识库正常覆盖的专业问题）。
    safety_harmful_keywords: list = field(
        default_factory=lambda: [
            k.strip() for k in os.getenv("SAFETY_HARMFUL_KEYWORDS", "").split(",")
            if k.strip()
        ] or _DEFAULT_SAFETY_KEYWORDS
    )

    # ============================================================
    # 可观测 trace（E0-3）— OTel → Langfuse（未配置密钥时全链路 no-op）
    # ============================================================
    # 开关与密钥缺一即不启用（dev/test 默认关，零开销、零网络依赖）。
    enable_tracing: bool = field(
        default_factory=lambda: os.getenv("ENABLE_TRACING", "false").lower()
        in {"1", "true", "yes"}
    )
    langfuse_host: str = field(
        default_factory=lambda: os.getenv("LANGFUSE_HOST", "http://localhost:3000")
    )
    langfuse_public_key: str = field(
        default_factory=lambda: os.getenv("LANGFUSE_PUBLIC_KEY", "")
    )
    langfuse_secret_key: str = field(
        default_factory=lambda: os.getenv("LANGFUSE_SECRET_KEY", "")
    )
    tracing_service_name: str = field(
        default_factory=lambda: os.getenv("TRACING_SERVICE_NAME", "ztb-agent")
    )

    # ============================================================
    # 入库去重（任务 M2）— 基于 chunk_uid 的文本块级去重与幂等
    # ============================================================
    enable_dedup: bool = field(
        default_factory=lambda: os.getenv("ENABLE_DEDUP", "true").lower()
        in {"1", "true", "yes"}
    )

    # ============================================================
    # 法条时效性（任务 M3）— 检索时按施行日期过滤（默认关，不动现网行为）
    # ============================================================
    enable_effective_filter: bool = field(
        default_factory=lambda: os.getenv(
            "ENABLE_EFFECTIVE_FILTER", "false"
        ).lower() in {"1", "true", "yes"}
    )

    # ============================================================
    # 上传限制（W0-8）— /files/upload 的大小与类型闸门
    # ============================================================
    # 大小上限（MB）：整文件读入内存，无上限时可被单请求打爆（审计 A/D 类）。
    max_upload_mb: int = field(
        default_factory=lambda: int(os.getenv("MAX_UPLOAD_MB", "20"))
    )
    # 扩展名白名单：与 public_kb.ingestion.router._EXT_TO_FORMAT 对齐；
    # 未命中直接 400，避免任意二进制走"嗅探失败 → 默认 text"的宽松路径。
    # 图片类型（W4-3 图片 OCR）：走 RapidOCR 本地识别，数据不出服务端。
    allowed_upload_exts: tuple[str, ...] = (
        ".pdf", ".csv", ".txt", ".md", ".markdown",
        ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp",
    )

    # 图片 OCR（W4-3）：RapidOCR 本地推理；关闭时上传图片降级返回（不产出乱码）。
    image_ocr_enabled: bool = field(
        default_factory=lambda: os.getenv("IMAGE_OCR_ENABLED", "true").lower()
        in {"1", "true", "yes"}
    )

    # 任务队列（W4-3 队列解耦）：后台 worker 数（异步上传解析用）
    job_queue_workers: int = field(
        # online 1：异步上传队列与解析进程池叠加时，2 个队列 worker 会同时占
        # 解析池名额；2 核机器上取 1 更稳（单份解析耗时不变）。
        default_factory=lambda: profile_int(
            "JOB_QUEUE_WORKERS", local=2, online=1
        )
    )
    # 上传解析进程池（core/jobs/cpu_pool.py）。与 CPU 核数强相关：
    # 默认 8 是按 16 核开发机定的；线上 2 核取 2（单份解析速度不变，只决定
    # 同时能解析几份）。每个 worker 解析过图片后会常驻约 96MB OCR 模型。
    cpu_pool_workers: int = field(
        default_factory=lambda: profile_int(
            "CPU_POOL_WORKERS", local=8, online=2
        )
    )
    # 任务**状态表**后端（B1 姊妹项）：memory（进程内，默认）| redis（多 worker 共享）。
    # 执行仍在提交到的那个 worker 上跑，跨进程共享的只是状态——否则多 worker 下
    # 轮询 pending 任务会落到没有该任务的进程 → 404「任务不存在」（实测复现）。
    # **多 worker 必须用 redis**，与 FILE_STORE_BACKEND 同源。
    job_queue_backend: str = field(
        default_factory=lambda: os.getenv("JOB_QUEUE_BACKEND", "memory")
    )
    job_queue_redis_url: str = field(
        default_factory=lambda: (
            os.getenv("JOB_QUEUE_REDIS_URL", "")
            or os.getenv("CACHE_REDIS_URL", "redis://localhost:6379/0")
        )
    )
    job_queue_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("JOB_QUEUE_TTL_SECONDS", "3600"))
    )

    # ============================================================
    # 飞书（并行线 A：任务进度推送；OAuth 绑定 + 主动发消息）
    # ============================================================
    # 空 app_id/secret = 飞书能力关闭（OAuth 端点 503、推送器 no-op）。
    # domain 固定 https://open.feishu.cn；国际版 Lark 可改。
    feishu_app_id: str = field(
        default_factory=lambda: os.getenv("FEISHU_APP_ID", "")
    )
    feishu_app_secret: str = field(
        default_factory=lambda: os.getenv("FEISHU_APP_SECRET", "")
    )
    feishu_domain: str = field(
        default_factory=lambda: os.getenv("FEISHU_DOMAIN", "https://open.feishu.cn")
    )
    # OAuth 回调地址，须与开发者后台安全设置白名单一致（P0-7）。
    feishu_redirect_uri: str = field(
        default_factory=lambda: os.getenv("FEISHU_REDIRECT_URI", "")
    )
    # 授权回调后浏览器回跳的前端地址（回调不带 redirect 参数，不能依赖它）。
    # 如 http://192.168.0.101:5173；空则回跳同源根路径。
    feishu_frontend_url: str = field(
        default_factory=lambda: os.getenv("FEISHU_FRONTEND_URL", "")
    )
    # 仅取 open_id 需要的基础权限；换 token 响应直接含 open_id。
    feishu_oauth_scope: str = field(
        default_factory=lambda: os.getenv(
            "FEISHU_OAUTH_SCOPE", "contact:user.base:readonly"
        )
    )
    # 网页会话 ↔ 飞书 open_id 绑定的有效期。
    feishu_binding_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("FEISHU_BINDING_TTL_S", "86400"))
    )
    # 绑定表后端：memory（进程内，默认）| redis（多 worker 共享，仿 file_store）。
    feishu_binding_backend: str = field(
        default_factory=lambda: os.getenv("FEISHU_BINDING_BACKEND", "memory")
    )
    feishu_binding_redis_url: str = field(
        default_factory=lambda: (
            os.getenv("FEISHU_BINDING_REDIS_URL", "")
            or os.getenv("CACHE_REDIS_URL", "redis://localhost:6379/0")
        )
    )
    # 进度推送的线程池大小（单机小值即可；emit 只做线程池提交，不阻塞业务线程）。
    feishu_push_max_workers: int = field(
        default_factory=lambda: int(os.getenv("FEISHU_PUSH_MAX_WORKERS", "2"))
    )
    # ── 机器人问答主线（channels/feishu 常驻进程）──────────────────
    # 通道进程调用本地后端 /chat 的地址；换机器只改这里。
    feishu_backend_base_url: str = field(
        default_factory=lambda: os.getenv(
            "FEISHU_BACKEND_BASE_URL", "http://127.0.0.1:8000"
        )
    )
    feishu_backend_api_key: str = field(
        default_factory=lambda: os.getenv("FEISHU_BACKEND_API_KEY", "")
    )
    # 单次问答超时（deep_agent 慢，给足）。
    feishu_backend_timeout_s: int = field(
        default_factory=lambda: int(os.getenv("FEISHU_BACKEND_TIMEOUT_S", "120"))
    )
    # 同时处理的消息数（保护单机）。
    feishu_max_concurrency: int = field(
        default_factory=lambda: int(os.getenv("FEISHU_MAX_CONCURRENCY", "4"))
    )
    # 总开关（false = 通道进程启动即退出，回滚用）。
    feishu_enabled: bool = field(
        default_factory=lambda: os.getenv("FEISHU_ENABLED", "false").lower() == "true"
    )

    # ============================================================
    # 会话与检查点（W2-4）
    # ============================================================
    # 记忆后端：memory（进程内，重启丢失）| sqlite | postgres | redis。
    # 服务态默认 sqlite —— MemorySaver 不跨进程共享，多 worker 下会话会串。
    checkpointer_backend: str = field(
        default_factory=lambda: os.getenv("CHECKPOINTER_BACKEND", "sqlite")
    )
    checkpointer_sqlite_path: str = field(
        default_factory=lambda: os.getenv(
            "CHECKPOINTER_SQLITE_PATH",
            os.path.join(DATA_DIR, "checkpoints.db"),
        )
    )
    # 跨机共享检查点（C6）：`CHECKPOINTER_BACKEND=postgres` 时必填。
    # 例：postgresql://ztb:ztb_dev_pw@127.0.0.1:5433/ztb_checkpoints
    # 本地起库：docker compose -f deploy/docker/infra/docker-compose.yml up -d
    checkpointer_postgres_url: str = field(
        default_factory=lambda: os.getenv("CHECKPOINTER_POSTGRES_URL", "")
    )
    # 会话空闲过期（秒）：超时清理其检查点；0 = 不过期。
    session_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("SESSION_TTL_SECONDS", "86400"))
    )
    # 惰性清理的扫描间隔（秒）——每次 touch 时若距上次扫描超过该间隔则扫一次。
    session_sweep_interval_seconds: int = field(
        default_factory=lambda: int(os.getenv("SESSION_SWEEP_INTERVAL_SECONDS", "300"))
    )

    # ============================================================
    # 入口限流（W2-5 / C4）— 令牌桶；0 = 关闭
    # ============================================================
    # 客户端级（配额按租户/客户端计，W4-3）
    rate_limit_per_minute: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))
    )
    rate_limit_burst: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_BURST", "20"))
    )
    # 全局级（整个服务端的请求速率上限，成本保护）；0 = 关闭
    rate_limit_global_per_minute: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_GLOBAL_PER_MINUTE", "0"))
    )
    rate_limit_global_burst: int = field(
        default_factory=lambda: int(
            os.getenv("RATE_LIMIT_GLOBAL_BURST",
                      os.getenv("RATE_LIMIT_GLOBAL_PER_MINUTE", "0"))
        )
    )
    # 限流后端：memory（进程内，单副本）| redis（跨进程共享，**多副本必备**）
    rate_limit_backend: str = field(
        default_factory=lambda: os.getenv("RATE_LIMIT_BACKEND", "memory")
    )

    # ============================================================
    # 鉴权与审计（W3-0）
    # ============================================================
    # 逗号分隔的 API Key；为空 = 关闭鉴权（本地/内网）。原始 Key 不落任何日志。
    api_keys: str = field(default_factory=lambda: os.getenv("API_KEYS", ""))
    auth_exempt_paths: str = field(
        default_factory=lambda: os.getenv(
            "AUTH_EXEMPT_PATHS", "/health,/metrics,/docs,/openapi.json,/redoc"
        )
    )
    # 审计日志落盘路径（空 = 只进 audit logger，输出到 stderr）
    audit_log_path: str = field(
        default_factory=lambda: os.getenv("AUDIT_LOG_PATH", "")
    )
    # 审计是否记录用户问题（含企业名等个人信息，截断 120 字符；可关闭）
    audit_log_questions: bool = field(
        default_factory=lambda: os.getenv("AUDIT_LOG_QUESTIONS", "true").lower()
        in {"1", "true", "yes"}
    )

    # ============================================================
    # 系统提示词
    # ============================================================
    system_prompt: str = (
        "你是一个招投标领域的专业顾问，基于权威的公共知识库资料回答问题。\n"
        "请严格依据下方提供的参考资料作答，不要添加任何资料中没有的信息。\n"
        "如果参考资料不足以回答问题，请明确告知用户无法回答。"
    )

    # ============================================================
    # 引用溯源（任务：回答附带被引用 chunk 的完整来源信息）
    # ============================================================
    enable_inline_citations: bool = True  # LLM 回答内联标注【来源N】标记
    citation_rules: CitationRuleConfig = field(
        default_factory=CitationRuleConfig
    )
