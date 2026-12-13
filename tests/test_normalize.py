"""Unit tests for value normalisation and similarity."""
from __future__ import annotations

from app.services.normalize import (
    corporate_domain,
    email_domain,
    name_similarity,
    normalize_domain,
    normalize_email,
    normalize_name,
    normalize_phone,
)


def test_normalize_name_drops_brackets_and_legal_suffix() -> None:
    assert normalize_name("星澜智造科技（昆山）有限公司") == "星澜智造科技昆山"
    assert normalize_name("星澜智造科技昆山有限公司") == "星澜智造科技昆山"


def test_normalize_name_folds_case_width_and_spaces() -> None:
    assert normalize_name("  ACME  Robotics（苏州）有限公司 ") == "acmerobotics苏州"
    assert normalize_name("ＡＣＭＥ机器人有限公司") == "acme机器人"


def test_normalize_name_keeps_name_without_suffix() -> None:
    assert normalize_name("星澜智造") == "星澜智造"


def test_normalize_phone_handles_prefixes_and_separators() -> None:
    assert normalize_phone("0512-5700 1234") == "51257001234"
    assert normalize_phone("+86 512 5700 1234") == "51257001234"
    assert normalize_phone(None) == ""


def test_normalize_email_and_domain() -> None:
    assert normalize_email("  Contact@XingLan-Robot.Example ") == "contact@xinglan-robot.example"
    assert email_domain("contact@xinglan-robot.example") == "xinglan-robot.example"
    assert normalize_domain("https://www.XingLan-Robot.example/about") == "xinglan-robot.example"
    assert normalize_domain("www.xinglan-robot.example") == "xinglan-robot.example"


def test_corporate_domain_rejects_free_mail() -> None:
    assert corporate_domain("xinglan-robot.example") == "xinglan-robot.example"
    assert corporate_domain("qq.com") == ""
    assert corporate_domain("") == ""


def test_identical_names_have_similarity_one() -> None:
    assert name_similarity("星澜智造科技昆山", "星澜智造科技昆山") == 1.0


def test_containment_scores_above_plain_ratio() -> None:
    contained = name_similarity("星澜智造科技昆山", "星澜智造科技昆山园区")
    unrelated = name_similarity("星澜智造科技昆山", "星海智造科技有限公司")
    assert contained == 0.92
    assert unrelated < 0.72
    assert contained > unrelated
