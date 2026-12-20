"""
api/documents.py 文档预览端点测试 — GET /{id}/file 与 GET /{id}/preview

覆盖的契约:
  1. 上传后原件真实落盘 (预览功能的**前提**: 原件从未落盘过)
  2. /file 返回原始字节 + 正确 Content-Type + inline disposition
  3. /preview 对 md/txt 返回原文, 对 docx 返回 HTML
  4. 权限不足 → 404 (不是 403: 不泄露文档存在性)
  5. 路径穿越 → 404, 不泄漏 UPLOAD_DIR 之外的文件
  6. 存量文档 (无 file_path) → 404 + 明确可行动的提示
  7. 无 token → 401
  8. docx_to_html 对 <script> 转义 (XSS 回归守卫)
"""

import io
import os
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient

# ============================================================
# fixtures
# ============================================================

@pytest.fixture
def preview_client(tmp_db_path):
    """admin 登录的 TestClient (上传时 mock 掉真正的导入流水线).

    ⚠️ 切片 5.5：这里**不**走 `admin_api.seed_initial_admin()`。
       理由: 那条路径正在被 admin.py 的迁移改写（app/modules/admin/router.py 由
       切片 5 的其它执行者负责），而本文件要守的性质是
       **"文档预览端点的行为"**，不是"admin 种子怎么建" ⇒ 用例不该
       被 admin 层的迁移细节绑住。
       ⇒ 权限位仍由 `admin_api._ensure_tables()` 播种（系统角色
       role_admin + 权限码），用户本身用 `app.auth.user_repo` 建。
    """
    from app.modules.admin import router as admin_api
    from app.auth.password import hash_password
    from app.auth.user_repo import (
        create_user,
        get_user_by_username,
        update_password_hash,
    )
    from app.main import app

    pwd = "admin123456"
    with patch("app.modules.documents.router.run_ingest"), \
         patch("app.knowledge.ingestion.ingest.run_ingest"):
        client = TestClient(app)
        admin_api._ensure_tables()
        user = get_user_by_username("admin")
        if user is None:
            create_user(
                "admin",
                hash_password(pwd),
                role_ids=["role_admin"],
                team_id="team_default",
            )
        else:
            # 测试库是**共用**的（PG 时代不再每个用例一份临时库）
            # ⇒ 上一轮跑过的 admin 可能存在但密码不同 ⇒ 统一重置。
            update_password_hash(user["id"], hash_password(pwd))
        r = client.post("/api/auth/login",
                        json={"username": "admin", "password": pwd})
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        yield client, {"Authorization": f"Bearer {token}"}


def _upload(client, headers, name, content, ctype="text/plain"):
    """上传并返回 doc_id (不跑真实导入)."""
    with patch("app.modules.documents.router.run_ingest"):
        r = client.post(
            "/api/documents/upload",
            files={"file": (name, content, ctype)},
            headers=headers,
        )
    assert r.status_code == 200, r.text
    return r.json()["doc_id"]


def _mark_ready(doc_id):
    """把文档从 processing 改成 ok (预览前先脱离导入中状态)."""
    from app.knowledge.ingestion.ingest import _update_doc
    _update_doc(doc_id, status="ok", doc_status="published")


# ============================================================
# 1. 上传落盘 (预览的前提)
# ============================================================

class TestOriginalFilePersistence:

    def test_upload_persists_original_to_disk(self, preview_client):
        """⭐ 上传后原件必须真实存在于 UPLOAD_DIR ——
        预览功能的全部前提; 原件没落盘, /file 与 /preview 都无从谈起."""
        from pathlib import Path

        from app import config
        client, headers = preview_client
        doc_id = _upload(client, headers, "keep.md", b"# keep me")

        files = list(Path(config.settings.UPLOAD_DIR).glob(f"{doc_id}*"))
        assert len(files) == 1, f"原件未落盘: {files}"
        assert files[0].read_bytes() == b"# keep me"
        # 扩展名保留, 但文件名主体必须是 doc_id (不是用户原始名)
        assert files[0].name == f"{doc_id}.md"

    def test_file_path_recorded_in_db(self, preview_client):
        """documents 表记录 file_path, 供预览端点定位."""
        from app.knowledge.ingestion.ingest import get_document
        client, headers = preview_client
        doc_id = _upload(client, headers, "rec.md", b"x")
        doc = get_document(doc_id)
        assert doc["file_path"]
        assert doc["file_path"].endswith(f"{doc_id}.md")

    def test_unsafe_filename_does_not_escape_upload_dir(self, preview_client):
        """⭐ 原始文件名含 ../ 时, 落盘路径必须仍在 UPLOAD_DIR 内。
        磁盘文件名用的是服务端 doc_id, 与用户输入无关。"""
        from pathlib import Path

        from app import config
        client, headers = preview_client
        doc_id = _upload(client, headers, "../../evil.md", b"pwn")
        root = Path(config.settings.UPLOAD_DIR).resolve()
        stray = list(root.parent.glob("evil*"))
        assert not stray, f"文件逃逸出 UPLOAD_DIR: {stray}"
        # 且文件确实落在 UPLOAD_DIR 内
        assert list(root.glob(f"{doc_id}*"))


# ============================================================
# 2. GET /{id}/file
# ============================================================

class TestFileEndpoint:

    def test_returns_original_bytes(self, preview_client):
        client, headers = preview_client
        payload = b"# original content"
        doc_id = _upload(client, headers, "raw.md", payload)
        _mark_ready(doc_id)

        r = client.get(f"/api/documents/{doc_id}/file", headers=headers)
        assert r.status_code == 200, r.text
        assert r.content == payload

    def test_content_disposition_is_inline(self, preview_client):
        """⭐ PDF 必须 inline —— attachment 会让浏览器直接下载,
        表现就是"点了一下什么都没发生, 文件倒下来了"."""
        client, headers = preview_client
        doc_id = _upload(client, headers, "x.md", b"data")
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/file", headers=headers)
        assert "inline" in r.headers.get("content-disposition", "")

    def test_disposition_uses_original_name(self, preview_client):
        """⭐ 中文文件名必须能预览。

        HTTP 头按 latin-1 编码, 中文名直接进 `filename=` 会抛
        UnicodeEncodeError → 整个响应 500 (实测踩过: "季度报告.md" 打不开)。
        修法: filename= 只给 ASCII 兜底名, 真实名走 RFC 5987 的 filename*=。
        """
        client, headers = preview_client
        doc_id = _upload(client, headers, "季度报告.md", b"data")
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/file", headers=headers)
        assert r.status_code == 200, r.text
        cd = r.headers.get("content-disposition", "")
        assert "inline" in cd
        # 真实中文名以 UTF-8 percent-encoding 形式出现在 filename* 中
        assert "filename*=UTF-8''" in cd
        from urllib.parse import unquote
        assert "季度报告.md" in unquote(cd)

    def test_requires_auth(self, preview_client):
        """无 token → 401。

        ⚠️ 用 admin 先上传拿到 doc_id, 再**完全不带 header** 去取;
        而不是拿假 token 去上传 —— 假 token 在登录那步就 401 了,
        测到的其实是"上传要鉴权", 与用例名 (取原件要鉴权) 不符。
        """
        client, headers = preview_client
        doc_id = _upload(client, headers, "a.md", b"a")
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/file")
        assert r.status_code == 401

    def test_preview_requires_auth(self, preview_client):
        client, headers = preview_client
        doc_id = _upload(client, headers, "b.md", b"b")
        _mark_ready(doc_id)
        assert client.get(f"/api/documents/{doc_id}/preview").status_code == 401


# ============================================================
# 3. GET /{id}/preview
# ============================================================

class TestPreviewEndpoint:

    def test_markdown_returns_raw_text(self, preview_client):
        client, headers = preview_client
        doc_id = _upload(client, headers, "p.md", "# 标题\n\n正文".encode())
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/preview", headers=headers)
        assert r.status_code == 200
        assert "标题" in r.text
        assert "text/plain" in r.headers.get("content-type", "")

    def test_text_returns_raw_text(self, preview_client):
        client, headers = preview_client
        doc_id = _upload(client, headers, "p.txt", b"plain content")
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/preview", headers=headers)
        assert r.status_code == 200
        assert "plain content" in r.text

    def test_docx_returns_html(self, preview_client):
        """docx 由后端转 HTML (浏览器渲染不了 docx)。"""
        from docx import Document as DocxDocument
        buf = io.BytesIO()
        d = DocxDocument()
        d.add_heading("标题一", level=1)
        d.add_paragraph("正文段落")
        t = d.add_table(rows=1, cols=2)
        t.rows[0].cells[0].text = "工单号"
        t.rows[0].cells[1].text = "INC-001"
        d.save(buf)

        client, headers = preview_client
        doc_id = _upload(
            client, headers, "p.docx", buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/preview", headers=headers)
        assert r.status_code == 200, r.text
        assert "text/html" in r.headers.get("content-type", "")
        assert "<h1>" in r.text
        assert "正文段落" in r.text
        assert "<table" in r.text
        assert "INC-001" in r.text

    def test_pdf_uses_file_endpoint_not_preview(self, preview_client):
        """PDF 走 /file 交给浏览器原生查看器 (保留版式), 不走后端转换。"""
        client, headers = preview_client
        doc_id = _upload(client, headers, "p.pdf", b"%PDF-1.4 fake",
                         "application/pdf")
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/preview", headers=headers)
        assert r.status_code == 400
        assert "/file" in r.json()["detail"]

    def test_nosniff_header_present(self, preview_client):
        """ⓘ 防 MIME 嗅探: 预览返回的文本不能被浏览器当 HTML 解析。"""
        client, headers = preview_client
        doc_id = _upload(client, headers, "s.md", b"text")
        _mark_ready(doc_id)
        r = client.get(f"/api/documents/{doc_id}/preview", headers=headers)
        assert r.headers.get("x-content-type-options") == "nosniff"


# ============================================================
# 4. 权限 (404 而非 403 — 不泄露存在性)
# ============================================================

class TestPreviewPermissions:

    @staticmethod
    def _login_as_viewer(client) -> dict:
        """造一个 viewer 用户并登录, 返回 Authorization 头.

        ⚠️ 这里**不允许 skip**: 权限是本功能最关键的边界,
        用例一旦跳过就等于没人验证, 而"平时是绿的"骗不了人。
        viewer 只读 public, 没有 doc:read:confidential, 正好用来验证拒绝路径。
        """
        from app.modules.admin import router as admin_api
        from app.auth.password import hash_password
        from app.auth.user_repo import create_user, get_user_by_username
        admin_api._ensure_tables()
        if get_user_by_username("viewer1") is None:
            create_user("viewer1", hash_password("viewer123456"),
                        role_ids=["role_viewer"], must_change_password=False)
        r = client.post("/api/auth/login",
                        json={"username": "viewer1", "password": "viewer123456"})
        assert r.status_code == 200, f"viewer 登录失败: {r.text}"
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_confidential_file_denied_with_404(self, preview_client):
        """⭐ 无权限取原件 → 404 而非 403。

        403 会让攻击者用状态码枚举"哪些文档存在", 404 则不可区分;
        这与既有 GET /{doc_id} 的语义必须一致, 不能新端点开了个口子。
        """
        from app.knowledge.ingestion.ingest import _update_doc
        client, headers = preview_client
        doc_id = _upload(client, headers, "secret.md", b"classified")
        _mark_ready(doc_id)
        _update_doc(doc_id, security_level="confidential")

        vh = self._login_as_viewer(client)
        r = client.get(f"/api/documents/{doc_id}/file", headers=vh)
        assert r.status_code == 404, f"期望 404, 实得 {r.status_code}"
        assert "classified" not in r.text

    def test_confidential_preview_denied_with_404(self, preview_client):
        from app.knowledge.ingestion.ingest import _update_doc
        client, headers = preview_client
        doc_id = _upload(client, headers, "secret2.md", b"classified")
        _mark_ready(doc_id)
        _update_doc(doc_id, security_level="confidential")
        vh = self._login_as_viewer(client)
        r = client.get(f"/api/documents/{doc_id}/preview", headers=vh)
        assert r.status_code == 404

    def test_permission_denied_looks_identical_to_missing(self, preview_client):
        """⭐ 越权访问与文档不存在必须返回**完全相同**的响应,
        否则状态码/文案差异就成了存在性预言机。"""
        from app.knowledge.ingestion.ingest import _update_doc
        client, headers = preview_client
        doc_id = _upload(client, headers, "hidden.md", b"data")
        _mark_ready(doc_id)
        _update_doc(doc_id, security_level="confidential")
        vh = self._login_as_viewer(client)

        denied = client.get(f"/api/documents/{doc_id}/file", headers=vh)
        absent = client.get("/api/documents/doc_does_not_exist/file", headers=vh)
        assert denied.status_code == absent.status_code == 404
        assert denied.json()["detail"] == absent.json()["detail"]


# ============================================================
# 5. 路径穿越防护
# ============================================================

class TestPathTraversalDefense:

    def test_tampered_file_path_outside_upload_dir_is_rejected(self, preview_client):
        """⭐ DB 里的 file_path 被篡改到 UPLOAD_DIR 之外 → 404,
        绝不把该文件吐出去。写入侧已用 doc_id 挡住, 这是读取侧的最后一道。"""
        from pathlib import Path

        from app.config import settings
        from app.knowledge.ingestion.ingest import _update_doc

        secret = Path(settings.UPLOAD_DIR).parent.parent / "secret_outside.txt"
        secret.write_text("TOP SECRET", encoding="utf-8")

        client, headers = preview_client
        doc_id = _upload(client, headers, "t.md", b"data")
        _mark_ready(doc_id)
        _update_doc(doc_id, file_path=str(secret))

        r = client.get(f"/api/documents/{doc_id}/file", headers=headers)
        assert r.status_code == 404
        assert "TOP SECRET" not in r.text

    def test_parent_traversal_relative_path_rejected(self, preview_client):
        from app.knowledge.ingestion.ingest import _update_doc
        client, headers = preview_client
        doc_id = _upload(client, headers, "t2.md", b"data")
        _mark_ready(doc_id)
        _update_doc(doc_id, file_path="../../../../etc/passwd")
        r = client.get(f"/api/documents/{doc_id}/file", headers=headers)
        assert r.status_code == 404


# ============================================================
# 6. 存量文档 (未保留原件)
# ============================================================

class TestLegacyDocuments:

    def test_legacy_doc_returns_actionable_message(self, preview_client):
        """⭐ 存量文档导入时没存过原件。必须**如实说明原因和补救办法**,
        不能空白、不能伪造内容 (约定 #14: 不吭声 = 把故障伪装成正常)。"""
        from app.knowledge.ingestion.ingest import _update_doc
        client, headers = preview_client
        doc_id = _upload(client, headers, "old.md", b"data")
        _mark_ready(doc_id)
        _update_doc(doc_id, file_path="")  # 模拟旧版本记录

        r = client.get(f"/api/documents/{doc_id}/file", headers=headers)
        assert r.status_code == 404
        detail = r.json()["detail"]
        assert "未保留原文件" in detail
        assert "重新上传" in detail

    def test_legacy_doc_preview_also_404(self, preview_client):
        from app.knowledge.ingestion.ingest import _update_doc
        client, headers = preview_client
        doc_id = _upload(client, headers, "old2.md", b"data")
        _mark_ready(doc_id)
        _update_doc(doc_id, file_path="")
        r = client.get(f"/api/documents/{doc_id}/preview", headers=headers)
        assert r.status_code == 404

    def test_file_deleted_from_disk_returns_clear_message(self, preview_client):
        """记录在案但文件不在 (被外部清理) → 如实说明, 不伪装成有."""
        from pathlib import Path

        from app import config
        client, headers = preview_client
        doc_id = _upload(client, headers, "gone.md", b"data")
        _mark_ready(doc_id)
        for f in Path(config.settings.UPLOAD_DIR).glob(f"{doc_id}*"):
            f.unlink()
        r = client.get(f"/api/documents/{doc_id}/file", headers=headers)
        assert r.status_code == 404
        assert "不存在" in r.json()["detail"]


# ============================================================
# 7. 写盘失败不阻断导入 (约定 #14)
# ============================================================

class TestWriteFailureDegradation:

    def test_disk_write_failure_still_imports(self, preview_client):
        """原件存不下 (磁盘满/目录不可写) 不能让整条导入链路失败 ——
        预览是增强能力, 不能反噬主功能。但必须 logger.warning。"""
        from app.knowledge.ingestion.ingest import get_document
        client, headers = preview_client
        # ⚠️ patch 目标必须是 **调用方** 的模块属性:
        #   api/documents.py 写的是 `from app.knowledge.ingestion.ingest import
        #   save_original_file`, 名字已绑到 documents 模块上。
        #   patch 源模块对它无效 (原实现就是这么跑通的, 断言却失败)。
        with patch("app.modules.documents.router.save_original_file", return_value=""):
            with patch("app.modules.documents.router.run_ingest"):
                r = client.post(
                    "/api/documents/upload",
                    files={"file": ("nofile.md", b"data", "text/plain")},
                    headers=headers,
                )
        assert r.status_code == 200, r.text
        doc_id = r.json()["doc_id"]
        doc = get_document(doc_id)
        # 导入继续, 记录仍在, 只是不可预览
        assert doc is not None
        assert doc["file_path"] == ""


# ============================================================
# 8. XSS 回归守卫 (最关键的单测)
# ============================================================

class TestDocxXssDefense:

    def _docx_with(self, text):
        from docx import Document as DocxDocument
        buf = io.BytesIO()
        d = DocxDocument()
        d.add_paragraph(text)
        d.save(buf)
        return buf.getvalue()

    def test_script_tag_is_escaped(self):
        """⭐ 段落里的 <script> 必须被转义 ——
        否则用户上传的文档就能在打开预览时执行脚本,
        读到 localStorage 里的 JWT。"""
        from app.knowledge.ingestion.docx_to_html import docx_to_html
        raw = self._docx_with("<script>alert('xss')</script>")
        out = docx_to_html(raw)
        assert "<script>" not in out
        assert "&lt;script&gt;" in out

    def test_img_onerror_is_escaped(self):
        from app.knowledge.ingestion.docx_to_html import docx_to_html
        raw = self._docx_with('<img src=x onerror="alert(1)">')
        out = docx_to_html(raw)
        assert "<img" not in out
        assert "&lt;img" in out

    def test_only_whitelist_tags_emitted(self):
        """转换器只输出白名单标签, 属性一律不带 ——
        即使转义失效, 攻击者也造不出可执行标签。

        ⚠️ 断言要点: 判据是**没有真的标签开口**, 不是输出里搜不到 "src="。
        文档正文里出现 "<iframe src=evil>" 时, 转义后的 `&lt;iframe src=evil&gt;`
        里同样含有 "src=" 字样 —— 那是**被转义的文本内容**, 浏览器当纯文本渲染,
        搜字面量会误判成漏网。真正要保证的是 `<iframe` 这种标签开口不存在。"""
        from app.knowledge.ingestion.docx_to_html import docx_to_html
        raw = self._docx_with("<iframe src=evil></iframe>")
        out = docx_to_html(raw)
        assert "<iframe" not in out          # 标签开口不存在
        assert "&lt;iframe" in out           # 以转义文本形式存在
        # 输出的标签只可能来自白名单
        import re
        for tag in re.findall(r"<\s*([a-zA-Z0-9]+)", out):
            assert tag.lower() in {"p", "h1", "h2", "h3", "h4", "h5", "h6",
                                   "table", "tr", "td", "em"}, f"非白名单标签 {tag}"

    def test_heading_style_maps_to_tag(self):
        from app.knowledge.ingestion.docx_to_html import docx_to_html
        raw = self._docx_with("普通段落")
        out = docx_to_html(raw)
        assert "<p>" in out

    def test_empty_doc_returns_placeholder_not_empty(self):
        from app.knowledge.ingestion.docx_to_html import docx_to_html
        from docx import Document as DocxDocument
        buf = io.BytesIO()
        DocxDocument().save(buf)
        out = docx_to_html(buf.getvalue())
        assert "没有可显示的文本内容" in out
