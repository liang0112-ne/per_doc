"""密钥派生与机密数据的加解密。

**为什么需要这一层**：模型 API Key 是**业务配置**（必须能在后台改、免重启生效），
但它同时是**机密**（泄露即等于被别人盗刷）。

矛盾由两条规则化解：

- **规则 A12**：模型配置的唯一权威源是数据库 —— 所以它不能只活在环境变量里；
- **规则 A13**：API Key 在 per_doc 侧**加密存储**，agent 侧只在内存中短暂持有。

**主密钥从哪来**：`PER_DOC_SECRET_KEY`。它是**主密钥**而非模型配置，
必须由部署方在环境变量里配置一次 —— 主密钥进代码库 = 泄露全部。
这是合理的分工：主密钥是部署参数，模型 Key 是业务配置。

**为什么要 HKDF 派生而不是直接用**：``PER_DOC_SECRET_KEY`` 同时用于会话签名。
如果直接拿它当 Fernet 密钥，一个密钥泄露会同时丢掉会话与模型配置。
用 HKDF-SHA256 按「用途」派生出互不相关的子密钥，两者互不影响。

**Fernet 而不是 AES-GCM**：Fernet 自带**完整性校验**（密文被篡改会解密失败
而不是返回垃圾数据），且 API 简单到不会用错 —— 对「存个 Key」这种场景足够了。
"""

from __future__ import annotations

import base64
import logging
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings
from app.core.exceptions import ValidationError

logger = logging.getLogger(__name__)

# 派生密钥的用途标签：不同用途派生出互不相关的子密钥。
# 新增用途时追加标签，**不要复用旧标签** —— 复用等于把两个域的密钥混在一起。
PURPOSE_MODEL_API_KEY = "per_doc/agent/model-api-key"
# 检索分组里的嵌入 API Key（与模型 Key 分属不同域，独立派生）
PURPOSE_EMBEDDING_API_KEY = "per_doc/agent/embedding-api-key"
# 联网搜索分组的外部 API Key
PURPOSE_WEB_SEARCH_API_KEY = "per_doc/agent/web-search-api-key"

# HKDF 输出长度（Fernet 要求 32 字节的 urlsafe-base64 密钥）
_DERIVED_KEY_LENGTH = 32

# 脱敏时保留的末尾字符数
_MASK_TAIL = 4
# 脱敏后的固定前缀
_MASK_PREFIX = "****"


@lru_cache(maxsize=8)
def _derive_key(secret_key: str, purpose: str) -> bytes:
    """从主密钥派生用途子密钥。

    Args:
        secret_key: 主密钥（``PER_DOC_SECRET_KEY``）。
        purpose: 用途标签。

    Returns:
        Fernet 可直接使用的 32 字节 urlsafe-base64 密钥。
    """
    derived = HKDF(
        algorithm=hashes.SHA256(),
        length=_DERIVED_KEY_LENGTH,
        salt=None,
        info=purpose.encode("utf-8"),
    ).derive(secret_key.encode("utf-8"))
    return base64.urlsafe_b64encode(derived)


def _fernet(purpose: str) -> Fernet:
    """构造指定用途的 Fernet 实例。

    Args:
        purpose: 用途标签。

    Returns:
        Fernet 实例。

    Raises:
        ValidationError: 主密钥为空（未配置）—— fail-closed，不允许用空密钥加密。
    """
    secret_key = settings.secret_key
    if not secret_key:
        raise ValidationError("主密钥未配置，无法安全存储机密数据")
    return Fernet(_derive_key(secret_key, purpose))


def encrypt(plaintext: str, *, purpose: str = PURPOSE_MODEL_API_KEY) -> str:
    """加密一段明文。

    Args:
        plaintext: 待加密的明文。
        purpose: 用途标签，决定使用哪个派生子密钥。

    Returns:
        可安全落库的密文（urlsafe base64 文本）。

    Raises:
        ValidationError: 主密钥未配置。
    """
    if plaintext == "":
        return ""
    token = _fernet(purpose).encrypt(plaintext.encode("utf-8"))
    return token.decode("ascii")


def decrypt(token: str, *, purpose: str = PURPOSE_MODEL_API_KEY) -> str:
    """解密一段密文。

    Args:
        token: 落库的密文。
        purpose: 用途标签。

    Returns:
        解密后的明文；密文为空时返回空字符串。

    Raises:
        ValidationError: 密文格式非法、解密失败（密钥被改过或密文被篡改）。
    """
    if not token:
        return ""
    try:
        plain = _fernet(purpose).decrypt(token.encode("ascii"))
    except (InvalidToken, ValueError) as exc:
        # 密文与主密钥不匹配 —— 通常是「改了 PER_DOC_SECRET_KEY 但没重新保存档案」
        raise ValidationError("密文无法解密，请检查主密钥是否被更换过") from exc
    return plain.decode("utf-8")


def mask(secret: str | None) -> str:
    """把机密脱敏成可安全展示的形态。

    脱敏形态为 ``sk-****abcd``：保留前缀提示与末尾 4 位，
    既能让管理员确认「这是我把的那把 Key」，又不泄露完整值（规则 A13）。

    Args:
        secret: 明文机密。

    Returns:
        脱敏后的字符串；输入为空时返回空字符串。
    """
    if not secret:
        return ""
    if len(secret) <= _MASK_TAIL:
        return _MASK_PREFIX
    return f"{_MASK_PREFIX}{secret[-_MASK_TAIL:]}"


__all__ = [
    "PURPOSE_EMBEDDING_API_KEY",
    "PURPOSE_MODEL_API_KEY",
    "PURPOSE_WEB_SEARCH_API_KEY",
    "decrypt",
    "encrypt",
    "mask",
]
