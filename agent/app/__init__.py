"""agent 服务应用包。

独立于 per_doc 后端（规则 A1 / A2）：本包不 import per_doc 的任何模块，
per_doc 后端也不 import 本包 —— 两侧只通过 HTTP + JSON 契约耦合。
"""

from __future__ import annotations
