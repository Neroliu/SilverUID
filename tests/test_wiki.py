from __future__ import annotations

import json
import asyncio
from io import BytesIO
from pathlib import Path

from PIL import Image

from SilverUID.silver_wiki.draw_wiki import (
    draw_motive_card,
    draw_char_list_card,
    draw_char_skills_card,
    draw_motive_list_card,
    draw_char_persona_card,
    draw_char_overview_card,
)
from SilverUID.silver_wiki.wiki_store import WikiStore


def _make_sample_wiki_store(tmp_path: Path) -> WikiStore:
    chars_path = tmp_path / "characters.json"
    motives_path = tmp_path / "motives.json"

    chars_path.write_text(
        json.dumps(
            {
                "characters": {
                    "厄什栗": {
                        "id": 1501,
                        "key": "cinderella",
                        "name": "厄什栗",
                        "title": "灰姑娘",
                        "aliases": ["厄什栗", "灰姑娘", "Ashley"],
                        "rarity": 5,
                        "element": "燃烧",
                        "identity": "英雄",
                        "bio": "身缠烈火，以决绝的姿态焚烬过去。",
                        "stats": [
                            {"key": "MAXHP", "label": "生命值", "value": "6624"},
                            {"key": "ATK", "label": "攻击力", "value": "453"},
                            {"key": "DEF", "label": "防御力", "value": "368"},
                        ],
                        "skills": [
                            {
                                "type": "常规攻击",
                                "name": "二次淬火链剑",
                                "brief": "最多 5 段连续攻击，命中敌人获得【复仇之火】。",
                                "intro": "普通攻击\n短按普攻，发动最多 5 段连续攻击，造成燃烧属性伤害。",
                            },
                            {
                                "type": "终结技",
                                "name": "灰烬重燃",
                                "brief": "进入淬火状态，大幅提升火焰伤害。",
                                "intro": "释放终结技，进入【淬火状态】，持续期间强化普攻与技能。",
                            },
                        ],
                        "personas": [
                            {
                                "point": 1,
                                "name": "将心封入谜题",
                                "description": "淬火状态期间，充能速率增加 92%，最终伤害提升 80%。",
                            },
                            {
                                "point": 2,
                                "name": "灰火不熄",
                                "description": "触发暴击时额外回复热能。",
                            },
                        ],
                    },
                    "法索": {
                        "id": 1003,
                        "key": "firtho",
                        "name": "法索",
                        "title": "医生",
                        "aliases": ["法索", "医生", "Firtho"],
                        "rarity": 4,
                        "element": "霜冻",
                        "identity": "援护",
                        "bio": "冷静严谨的诊疗师。",
                        "stats": [{"key": "MAXHP", "label": "生命值", "value": "5200"}],
                        "skills": [],
                        "personas": [],
                    },
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    motives_path.write_text(
        json.dumps(
            {
                "motives": {
                    "镜中你我之谜": {
                        "id": 12051001,
                        "key": "the_doppelganger_mystery",
                        "name": "镜中你我之谜",
                        "aliases": ["镜中你我之谜", "镜中你我", "The Doppelganger Mystery"],
                        "rarity": 5,
                        "identity": "英雄",
                        "description": "镜子的这头与那头——互为助手，互为侦探，互为因果。",
                        "base_stats": [
                            {"key": "ATK", "label": "攻击力", "value": "441"},
                            {"key": "MAXHP", "label": "生命值", "value": "2280"},
                        ],
                        "sub_stat_label": "攻击力百分比",
                        "sub_stat_value": "16%",
                        "effect_name": "镜中你我",
                        "effects": [
                            {"level": 1, "description": "攻击力提升 16%，释放奇袭技时重力伤害增加 10%。"},
                            {"level": 5, "description": "攻击力提升 32%，释放奇袭技时重力伤害增加 20%。"},
                        ],
                    },
                    "硬币之谜": {
                        "id": 12031001,
                        "key": "the_coin_mystery",
                        "name": "硬币之谜",
                        "aliases": ["硬币之谜", "硬币"],
                        "rarity": 3,
                        "identity": "英雄",
                        "description": "一枚两面刻痕微异的旧银币。",
                        "base_stats": [{"key": "ATK", "label": "攻击力", "value": "210"}],
                        "sub_stat_label": "生命值百分比",
                        "sub_stat_value": "12%",
                        "effect_name": "抛掷",
                        "effects": [{"level": 1, "description": "基础攻击伤害提升 10%。"}],
                    },
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    return WikiStore(chars_path, motives_path)


def test_wiki_store_lookup_and_suggestions(tmp_path: Path) -> None:
    store = _make_sample_wiki_store(tmp_path)
    assert store.is_ready is True
    assert store.char_count() == 2
    assert store.motive_count() == 2

    ch = store.find_character("灰姑娘")
    assert ch is not None and ch.name == "厄什栗"
    assert store.find_character("Ashley") is not None

    # 动机支持全名与去「之谜」简写
    m1 = store.find_motive("镜中你我之谜")
    m2 = store.find_motive("镜中你我")
    assert m1 is not None and m2 is not None
    assert m1.name == m2.name == "镜中你我之谜"

    # 模糊匹配建议
    assert "厄什栗" in store.suggest_characters("灰姑凉")
    assert "镜中你我之谜" in store.suggest_motives("镜中你")


def test_wiki_cards_render_valid_images(tmp_path: Path) -> None:
    store = _make_sample_wiki_store(tmp_path)
    char = store.find_character("厄什栗")
    motive = store.find_motive("镜中你我")
    assert char is not None and motive is not None

    cards = [
        asyncio.run(draw_char_overview_card(char)),
        asyncio.run(draw_char_skills_card(char)),
        asyncio.run(draw_char_persona_card(char)),
        asyncio.run(draw_motive_card(motive)),
        asyncio.run(draw_char_list_card(store.list_characters())),
        asyncio.run(draw_motive_list_card(store.list_motives())),
    ]
    for raw in cards:
        assert isinstance(raw, bytes) and len(raw) > 5000
        with Image.open(BytesIO(raw)) as im:
            assert im.width == 1080
            assert im.height > 300
