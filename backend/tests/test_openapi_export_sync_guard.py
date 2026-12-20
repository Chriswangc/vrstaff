"""M02：frontend/openapi.json 必须等于当前 app.openapi()。"""

from __future__ import annotations

from scripts.dev.export_openapi import OUTPUT, render


def test_openapi_export_is_in_sync() -> None:
    assert OUTPUT.is_file(), "frontend/openapi.json 尚未生成"
    assert OUTPUT.read_text(encoding="utf-8") == render(), (
        "frontend/openapi.json 已过期；运行 python scripts/dev/export_openapi.py"
    )


def test_doccrm_routes_are_in_openapi() -> None:
    text = render()
    for path in (
        "/api/workspace",
        "/api/crm/customers",
        "/api/finance/quotes",
        "/api/notifications",
    ):
        assert path in text
