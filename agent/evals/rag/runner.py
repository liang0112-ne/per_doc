"""RAG 检索质量评测的离线运行器（不联网、不调真实模型）。

**它做什么**：造一批内存文档 → 建索引 → 用标注集里的查询去检索 →
算 Recall@K / MRR。

**为什么用内存文档而不是真实文档库**：评测要能**离线跑**（CI 里跑、不花钱、
结果可复现）。真实文档库会变 —— 文档一改，标注就失效，指标也没有可比性。

**为什么标注的是文档 id 而不是切片 id**：切片是索引策略的产物，
改一次切片策略所有切片 id 全变，标注集就废了。文档 id 稳定。

**跑法**：

```bash
python -m evals.rag.runner              # 打印汇总
python -m evals.rag.runner --detail     # 打印逐条结果
```
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# 让脚本能直接 ``python -m evals.rag.runner`` 运行
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evals.rag.metrics import (  # noqa: E402
    DEFAULT_KS,
    RetrievalCase,
    RetrievalSummary,
    evaluate_case,
    load_dataset,
    summarize,
)

# 语料：文档 id → 文档。
#
# **为什么固定在这里而不是从文件读**：语料与标注集是**配套**的 ——
# 标注说的「文档 3 相关」指的就是这里的文档 3。
# 拆成两个文件反而要维护一份 id 对照表。
CORPUS: list[dict[str, Any]] = [
    {
        "id": 1,
        "space_id": 1,
        "name": "登录接口说明",
        "content": (
            "# 登录接口\n\n"
            "## 请求参数\n\n"
            "- username: 账号，必填\n"
            "- password: 密码，必填\n\n"
            "## 响应\n\n"
            "登录成功后返回 token，有效期 2 小时。\n\n"
            "## 超时\n\n"
            "本接口的默认超时时间为 30 秒，可通过环境变量 LOGIN_TIMEOUT 调整。\n\n"
            "## 限流\n\n"
            "同一 IP 每分钟最多请求 100 次，超过返回 429。\n\n"
            "## 文件上传\n\n"
            "单文件大小上限 50 MB，超出返回 413。\n\n"
            "## 分页\n\n"
            "列表接口使用 page 与 page_size 两个参数，page 从 1 开始。\n\n"
            "## 错误码\n\n"
            "401 表示未认证或 token 过期；403 表示无权限。\n\n"
            "## 新增接口\n\n"
            "新增接口需在 openapi.yaml 里声明，并在 review 分支提交 PR。"
        ),
    },
    {
        "id": 2,
        "space_id": 2,
        "name": "账户帮助",
        "content": (
            "# 账户帮助\n\n"
            "## 忘记密码\n\n"
            "1. 打开登录页，点击「忘记密码」。\n"
            "2. 输入注册邮箱，系统会发送重置链接。\n"
            "3. 点击链接后设置新密码，链接 15 分钟内有效。\n\n"
            "## 修改邮箱\n\n"
            "在「个人设置 - 邮箱」中修改，需要重新验证身份。\n\n"
            "## 密码策略\n\n"
            "密码长度至少 12 位，需包含大小写字母、数字与特殊字符。"
        ),
    },
    {
        "id": 3,
        "space_id": 3,
        "name": "部署指南",
        "content": (
            "# 部署指南\n\n"
            "## 环境变量\n\n"
            "- DB_HOST: 数据库主机地址\n"
            "- DB_PORT: 数据库端口，默认 5432\n"
            "- DATABASE_URL: 完整连接串，格式为 postgres://user:pass@host:5432/db\n"
            "- REDIS_URL: Redis 连接串\n\n"
            "## 启动\n\n"
            "配置好环境变量后执行 `make start` 即可。"
            "也可以用 docker compose up -d 拉起全套服务。\n\n"
            "## 缓存策略\n\n"
            "采用「写时失效 + 读时填充」，热点数据缓存在 Redis，TTL 为 10 分钟。\n\n"
            "## 扩容\n\n"
            "应用层无状态，可直接增加副本；数据库读写分离由 DBA 配置。"
        ),
    },
    {
        "id": 4,
        "space_id": 4,
        "name": "运维手册",
        "content": (
            "# 运维手册\n\n"
            "## 备份\n\n"
            "数据库每日 02:00 自动备份，保留 14 天。恢复用 `pg_restore`。\n\n"
            "## TLS 证书\n\n"
            "证书有效期 1 年，到期前 30 天由 cert-manager 自动续期。\n\n"
            "## 扩容\n\n"
            "数据库主库扩容需停机窗口；只读副本可在线扩容。\n\n"
            "## 告警\n\n"
            "磁盘使用率超过 85% 触发 PagerDuty 告警。"
        ),
    },
    {
        "id": 5,
        "space_id": 5,
        "name": "研发流程",
        "content": (
            "# 研发流程\n\n"
            "## 分支\n\n"
            "主干为 main，功能分支从 main 切出，合并前需通过 review。\n\n"
            "## 发布\n\n"
            "release 分支每周四发版，走灰度发布流程。\n\n"
            "## CI\n\n"
            "CI 流水线跑在 GitHub Actions 上，单元测试与 lint 是必过项。\n\n"
            "## 监控\n\n"
            "告警渠道为 PagerDuty 与企业微信群。\n\n"
            "## 缓存\n\n"
            "CI 使用 GitHub Actions 的依赖缓存加速构建。"
        ),
    },
]


@dataclass
class _Chunk:
    """内存切片。"""

    chunk_id: int
    document_id: int
    space_id: int
    ordinal: int
    heading_path: str
    content: str
    token_count: int = 0
    source_hash: str = ""
    bm25_score: float = 0.0
    vector_score: float = 0.0
    fused_score: float = 0.0
    stale: bool = False


@dataclass
class _SearchResult:
    """一次检索的结果。"""

    chunks: list[_Chunk] = field(default_factory=list)
    used_vector: bool = False
    used_keyword: bool = True
    degraded: bool = False


def _query_tokens(query: str) -> list[str]:
    """把查询串切成检索词（中文二元组 + 英文单词）。

    **为什么要二元组**：中文没有空格分词，整串匹配匹配不上。
    但「超时」「登录」这样的**二字组合**在正文里连续出现 ——
    二元组字面匹配能有效命中，且不引入分词依赖。

    **为什么要去掉停用词**：问句里的「怎么」「什么」不会出现在正文里，
    留着只会稀释匹配分数。

    Args:
        query: 查询串。

    Returns:
        检索词列表。
    """
    cleaned = query
    for stopword in (
        "怎么",
        "如何",
        "什么",
        "哪些",
        "多少",
        "是否",
        "可以",
        "需要",
        "是",
        "吗",
        "呢",
        "？",
        "?",
    ):
        cleaned = cleaned.replace(stopword, "")

    tokens: list[str] = []
    for part in re.split(r"[\s,，。、；;：:！!（）()]+", cleaned):
        if not part:
            continue
        if part.isascii():
            tokens.append(part.lower())
            continue
        for size in (2, 3):
            for index in range(len(part) - size + 1):
                tokens.append(part[index : index + size])
    return tokens


class _MemoryIndex:
    """内存索引：按二元组做字面匹配。

    **为什么不做向量**：评测要**离线可复现**。
    向量路依赖 embedding 模型 —— 那需要下载模型或调 API，
    既慢又不稳定。字面匹配足以验证「检索链路通不通、
    相关文档排得够靠前吗」。

    **这不是对生产检索的仿真**：它**测的是链路与排序逻辑**，
    不是 BM25 与 RRF 的调参效果。生产检索的效果评测需要
    真实语料 + 真实 embedding，属于「联网评测」范畴。
    """

    def __init__(self, corpus: list[dict[str, Any]]) -> None:
        """建索引。

        Args:
            corpus: 语料。
        """
        self.chunks: list[_Chunk] = []
        for document in corpus:
            self.chunks.append(
                _Chunk(
                    chunk_id=document["id"],
                    document_id=document["id"],
                    space_id=int(document["space_id"]),
                    ordinal=0,
                    heading_path=str(document["name"]),
                    content=str(document["content"]),
                    token_count=len(str(document["content"])),
                )
            )

    def search(
        self,
        query: str,
        *,
        space_ids: list[int] | None = None,
        top_k: int = 10,
    ) -> _SearchResult:
        """检索。

        Args:
            query: 查询串。
            space_ids: 限定的文档库。
            top_k: 返回条数。

        Returns:
            检索结果（按命中数降序）。
        """
        tokens = _query_tokens(query)
        lowered = query.lower()
        scored: list[tuple[int, _Chunk]] = []
        for chunk in self.chunks:
            if space_ids and chunk.space_id not in space_ids:
                continue
            content_lower = chunk.content.lower()
            hits = sum(1 for token in tokens if token in content_lower)
            # 整串命中额外加权 —— 「REDIS_URL」这种词整体出现时，
            # 说明是精确匹配，比拆散后各命中一个字要强。
            if lowered and lowered in content_lower:
                hits += 5
            if hits:
                scored.append((hits, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        return _SearchResult(
            chunks=[chunk for _, chunk in scored[:top_k]],
            used_vector=False,
            used_keyword=bool(scored),
        )


def run(
    cases: list[RetrievalCase] | None = None,
    ks: tuple[int, ...] = DEFAULT_KS,
    top_k: int = 10,
) -> RetrievalSummary:
    """跑一遍评测。

    Args:
        cases: 用例列表；为空时用默认标注集。
        ks: K 值集合。
        top_k: 每次检索取多少条。

    Returns:
        汇总。
    """
    targets = cases if cases is not None else load_dataset()
    index = _MemoryIndex(CORPUS)

    results = []
    for case in targets:
        outcome = index.search(
            case.query,
            space_ids=case.space_ids or None,
            top_k=top_k,
        )
        document_ids = [chunk.document_id for chunk in outcome.chunks]
        results.append(evaluate_case(case, document_ids, ks))

    return summarize(results, ks)


def main() -> int:
    """命令行入口。

    Returns:
        退出码（0 表示达标，1 表示不达标）。
    """
    parser = argparse.ArgumentParser(description="RAG 检索质量评测")
    parser.add_argument("--detail", action="store_true", help="打印逐条结果")
    parser.add_argument(
        "--min-recall",
        type=float,
        default=0.0,
        help="Recall@5（命中任一）的最低要求（低于则退出码为 1）",
    )
    parser.add_argument(
        "--min-mrr",
        type=float,
        default=0.0,
        help="MRR 的最低要求（低于则退出码为 1）",
    )
    args = parser.parse_args()

    summary = run()
    payload = summary.to_dict()

    if args.detail:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"用例数：{summary.total}")
        print(f"命中率：{summary.hit_rate:.2%}")
        for k, value in sorted(summary.recall.items()):
            print(f"Recall@{k}（全部相关）：{value:.2%}")
        for k, value in sorted(summary.any_recall.items()):
            print(f"Recall@{k}（命中任一）：{value:.2%}")
        print(f"MRR：{summary.mrr:.4f}")

    recall_at_5 = summary.any_recall.get(5, 0.0)
    if recall_at_5 < args.min_recall or summary.mrr < args.min_mrr:
        print(
            f"未达标：Recall@5={recall_at_5:.4f}（要求 ≥{args.min_recall}）、"
            f"MRR={summary.mrr:.4f}（要求 ≥{args.min_mrr}）",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CORPUS", "run"]
