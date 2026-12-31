# -*- coding: utf-8 -*-
"""音量面板卡片（KOOK 原始卡片 JSON）。

对应原 ``main1.py`` 的 ``vol_bar`` / ``build_vol_card``。
用原始 JSON 而不是 khl 的 card 模块，是因为按钮要 ``click: return-val`` 携带命令文本
（``/vol +5``），khl 的高层封装没有直接暴露这个字段。
"""
import json

CARD_THEME = "secondary"
BUTTON_BORDER = "primary"
BUTTON_SECONDARY = "secondary"


def vol_bar(percent: int, total: int = 10, maximum: int = 100) -> str:
    """把音量百分比画成字符条，如 ████████░░ 80%。"""
    filled = int(round(percent / maximum * total)) if maximum else 0
    filled = max(0, min(total, filled))
    return "█" * filled + "░" * (total - filled)


def _button(label: str, value: str, theme: str) -> dict:
    return {
        "type": "button",
        "theme": theme,
        "value": value,
        "click": "return-val",
        "text": {"type": "plain-text", "content": label},
    }


def build_vol_card(volume: int, step: int, maximum: int = 100) -> str:
    """构建音量面板卡片（type=10）：实时音量条 + 4 个调节按钮。"""
    big = step * 4
    text = (
        f"🔊 **当前音量** `{volume}%`\n"
        f"{vol_bar(volume, maximum=maximum)}\n"
        f"点按钮±{step}，或发 `/vol 50` 直接设定"
    )
    card = [{
        "type": "card",
        "theme": CARD_THEME,
        "size": "lg",
        "modules": [
            {"type": "section", "text": {"type": "kmarkdown", "content": text}},
            {"type": "action-group", "elements": [
                _button(f"−{big}", f"/vol -{big}", BUTTON_SECONDARY),
                _button(f"−{step}", f"/vol -{step}", BUTTON_SECONDARY),
                _button(f"+{step}", f"/vol +{step}", BUTTON_BORDER),
                _button(f"+{big}", f"/vol +{big}", BUTTON_BORDER),
            ]},
        ],
    }]
    return json.dumps(card, ensure_ascii=False)
