"""Harness 编排的声明式配置（DSL）。

**为什么用 YAML 而不是代码**：评审标准、任务类型、护栏阈值都是**会变的**，
而变的频率远高于代码。把它们放 YAML 意味着调整行为不用改代码、不用发版。

**配置与代码的边界**：

| 放 YAML | 放代码 |
|---|---|
| 评审标准（rubric） | 评审的**执行逻辑** |
| 任务类型关键词 | 任务类型的**识别逻辑** |
| 护栏阈值 | 护栏的**强制机制** |

换句话说：**YAML 声明「什么」，代码实现「怎么做」**。

**为什么评审以「规则评审为主」**：ERP-AGENT 用 grader 子 Agent 做结构化打分，
效果不错但每轮多一次模型调用。对 per_doc 而言，kb_qa 的评审标准是
「回答有没有引用、引用是否有效」—— 这类检查**用规则就能做，且更准**。
规则判断不了的部分（「有没有未核实断言」）才交给模型复核，且**可选**。

**降级策略**：配置文件缺失或解析失败时回退到内置默认值 ——
配置是辅助能力，不该让智能体起不来。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

# 内置默认配置
DEFAULT_CONFIG: dict[str, Any] = {
    "review": {
        "enabled": True,
        "max_iterations": 1,
        "min_length": 50,
        "trigger_keywords": [],
        "task_types": {},
        "rubrics": {
            "default": (
                "1. 回答直接回应了用户的问题\n"
                "2. 结论有依据，来自检索到的文档内容\n"
                "3. 没有编造不存在的文档、链接或数据"
            ),
        },
    },
    "guards": {
        "max_tool_calls": 8,
        "max_model_calls": 12,
        "max_context_documents": 8,
    },
}


def load_harness_config(config_path: Path | None = None) -> dict[str, Any]:
    """加载 Harness 配置。

    Args:
        config_path: 配置文件路径；为空时用模块目录下的 ``harness_config.yaml``。

    Returns:
        配置字典；文件缺失或解析失败时回退到默认配置。
    """
    path = config_path or DEFAULT_CONFIG_PATH
    if not path.exists():
        logger.warning("Harness 配置不存在于 %s，使用默认配置", path)
        return dict(DEFAULT_CONFIG)

    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError) as exc:
        logger.warning("读取 Harness 配置失败（%s），使用默认配置", type(exc).__name__)
        return dict(DEFAULT_CONFIG)

    if not isinstance(payload, dict):
        logger.warning("Harness 配置格式非法，使用默认配置")
        return dict(DEFAULT_CONFIG)

    return _merge(dict(DEFAULT_CONFIG), payload)


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归合并两个配置字典。

    **为什么要深合并**：YAML 里只想覆盖某个任务类型的 rubric，
    不该把其它任务类型的 rubric 一起清掉。

    Args:
        base: 基础配置。
        override: 覆盖配置。

    Returns:
        合并后的配置。
    """
    result = dict(base)
    for key, value in override.items():
        current = result.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            result[key] = _merge(current, value)
        else:
            result[key] = value
    return result


def detect_task_type(messages: list[Any], config: dict[str, Any]) -> str:
    """根据用户消息识别任务类型。

    **纯本地规则，零 LLM 调用** —— 任务类型只是「选哪套评审标准」的依据，
    为它额外调一次模型不划算。

    Args:
        messages: 消息列表。
        config: Harness 配置。

    Returns:
        任务类型；无命中时返回 ``"default"``。
    """
    task_types = config.get("review", {}).get("task_types", {})
    if not isinstance(task_types, dict) or not task_types:
        return "default"

    user_text = ""
    for message in reversed(messages or []):
        if getattr(message, "type", "") == "human":
            user_text = str(getattr(message, "content", "") or "")
            break
    if not user_text:
        return "default"

    best_type = "default"
    best_score = 0
    for task_type, spec in task_types.items():
        keywords = spec.get("keywords", []) if isinstance(spec, dict) else []
        score = sum(1 for keyword in keywords if keyword in user_text)
        if score > best_score:
            best_type = task_type
            best_score = score
    return best_type


def build_rubric(task_type: str, config: dict[str, Any]) -> str:
    """按任务类型取评审标准。

    Args:
        task_type: 任务类型。
        config: Harness 配置。

    Returns:
        评审标准文本；无匹配时取 ``default``。
    """
    rubrics = config.get("review", {}).get("rubrics", {})
    if not isinstance(rubrics, dict):
        return ""
    rubric = rubrics.get(task_type) or rubrics.get("default", "")
    return str(rubric).strip()


def guard_values(config: dict[str, Any]) -> dict[str, int]:
    """取护栏阈值。

    Args:
        config: Harness 配置。

    Returns:
        阈值字典。
    """
    guards = config.get("guards", {})
    if not isinstance(guards, dict):
        guards = {}
    defaults = DEFAULT_CONFIG["guards"]
    result: dict[str, int] = {}
    for key, default in defaults.items():
        try:
            result[key] = int(guards.get(key, default))
        except (TypeError, ValueError):
            result[key] = int(default)
    return result


DEFAULT_CONFIG_PATH = Path(__file__).parent / "harness_config.yaml"

__all__ = [
    "DEFAULT_CONFIG",
    "DEFAULT_CONFIG_PATH",
    "build_rubric",
    "detect_task_type",
    "guard_values",
    "load_harness_config",
]
