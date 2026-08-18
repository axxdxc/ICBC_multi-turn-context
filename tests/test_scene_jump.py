# -*- coding: utf-8 -*-
"""SceneJump + LegacyActionMenuAdapter 测试"""

from pipeline.scene_jump import SceneJump, LegacyActionMenuAdapter


def test_scene_registry_deposit():
    a = SceneJump().build_action("customer_insight.deposit", ["customer_insight.deposit"], ["C001"], "华为存款")
    assert a.scene_code == "GS014"
    assert a.params["customer_id"] == "C001" and a.params["tab"] == "deposit"
    assert "url" not in str(a).lower()                      # 不含 URL


def test_compare_priority():
    # 多意图：主意图场景优先
    acts = SceneJump().build_actions(["customer_insight.deposit", "customer_insight.loan"], ["C001"], "华为存款贷款")
    assert acts[0].scene_code == "GS014"
    assert acts[0].params["tab"] == "deposit"


def test_compare_multi_customer_ids():
    # 调整 8：compare 携带全部 customer_ids 列表
    a = SceneJump().build_action("customer_insight.compare", ["customer_insight.compare"], ["C007", "C008"], "比较格力电器珠海和武汉的存款")
    assert a.scene_code == "GS015"
    assert a.params["customer_ids"] == ["C007", "C008"]
    assert a.params["tab"] == "compare"


def test_coop_overview_vs_detail():
    # 调整 7：概览/下钻由 raw_query 判定（非 LLM answer_text）
    assert SceneJump().build_action("customer_insight.cooperation", ["customer_insight.cooperation"], ["C001"], "华为所有合作").params["tab"] == "cooperation"
    assert SceneJump().build_action("customer_insight.cooperation", ["customer_insight.cooperation"], ["C001"], "华为票据贴现").params["tab"] == "cooperation_item"


def test_legacy_adapter_no_url_in_core():
    a = SceneJump().build_action("customer_insight.deposit", ["customer_insight.deposit"], ["C001"], "华为存款")
    menu = LegacyActionMenuAdapter.to_action_menu(a)
    assert menu["enable_jump"] is True
    assert "system://customer_detail" in menu["target_url"]


def test_legacy_adapter_compare_url():
    a = SceneJump().build_action("customer_insight.compare", ["customer_insight.compare"], ["C007", "C008"], "比较格力")
    menu = LegacyActionMenuAdapter.to_action_menu(a)
    assert "system://customer_compare" in menu["target_url"]
    assert "C007,C008" in menu["target_url"]