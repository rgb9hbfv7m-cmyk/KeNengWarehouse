"""HTTP-only certificate enrollment portal; it does not expose warehouse APIs."""
from __future__ import annotations

from html import escape
from pathlib import Path
from flask import Flask, abort, send_file


def create_certificate_portal(profile_path: Path, ca_cert_path: Path,
                               https_url: str, fingerprint: str) -> Flask:
    portal = Flask("keneng_certificate_portal", static_folder=None)
    profile_path = Path(profile_path).resolve()
    ca_cert_path = Path(ca_cert_path).resolve()
    safe_https = escape(https_url)
    safe_fingerprint = escape(fingerprint)

    @portal.after_request
    def add_headers(response):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        return response

    @portal.get("/")
    def enrollment_home():
        html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow"><title>科能仓库系统 - iPhone 首次设置</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6f8;color:#17252e;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;padding:18px}}
main{{max-width:620px;margin:auto}}header{{background:#155e75;color:#fff;border-radius:16px;padding:18px}}
.card{{background:#fff;border-radius:14px;padding:17px;margin:14px 0;box-shadow:0 2px 12px #1830400b}}
h1{{font-size:21px;margin:0}}h2{{font-size:17px;margin:0 0 10px}}p,li{{line-height:1.65}}.btn{{display:block;text-align:center;text-decoration:none;background:#155e75;color:white;border-radius:11px;padding:14px;font-weight:700;margin:10px 0}}
.secondary{{background:#e6f1f5;color:#155e75}}.tip{{font-size:13px;color:#556771;overflow-wrap:anywhere}}code{{overflow-wrap:anywhere}}
</style></head><body><main>
<header><h1>科能仓库管理系统</h1><div>iPhone 首次 HTTPS 信任设置</div></header>
<section class="card"><h2>第 1 步：下载信任证书</h2>
<p>请确认手机与运行仓库程序的电脑连接在同一个可信任的 Wi-Fi / 局域网。iPhone 若询问 Safari 访问本地网络，请选择允许。</p>
<a class="btn" href="/ios-profile.mobileconfig">下载 iPhone 信任配置文件</a>
<a class="btn secondary" href="/root-ca.cer">下载根证书（安卓 / 备用）</a>
<p class="tip">证书指纹（SHA-256）：<br><code>{safe_fingerprint}</code><br>安装前请与 Windows 启动窗口显示的指纹逐字符核对；不一致时不要安装。</p></section>
<section class="card"><h2>安卓手机</h2><p>安卓浏览器若提示证书不受信任，可下载上方根证书并在系统「安全 / 加密与凭据」中安装 CA 证书。各品牌菜单名称可能不同。</p></section>
<section class="card"><h2>第 2 步：安装配置文件</h2>
<ol><li>下载后打开 iPhone「设置」。</li><li>进入「已下载描述文件」（部分系统显示在设置首页顶部），选择「科能仓库系统 HTTPS 信任证书」。</li><li>点击「安装」，按提示完成安装。</li></ol></section>
<section class="card"><h2>第 3 步：手动开启完全信任</h2>
<ol><li>打开「设置」→「通用」→「关于本机」。</li><li>进入「证书信任设置」。</li><li>在「启用对根证书的完全信任」下，开启「{escape('KeNeng Warehouse LAN Root CA')}」。</li><li>确认系统提示。</li></ol>
<p class="tip">仅安装描述文件还不够；iOS 手动安装的根证书不会自动获得 SSL 完全信任。</p></section>
<section class="card"><h2>第 4 步：打开仓库网页</h2>
<p>证书安装并开启完全信任后，再访问：</p><a class="btn" href="{safe_https}">打开科能仓库管理系统</a>
<p class="tip">如果证书安装后仍提示不安全，请关闭浏览器页面后重新打开，确认访问地址中的 IP 与电脑启动窗口显示的 IP 完全一致。</p></section>
<section class="card"><h2>安全说明</h2><p class="tip">本页面只提供公开根证书，不提供 CA 私钥或库存 API。请勿将此页面或 HTTPS 服务暴露到公网；只在可信任的仓库局域网内安装和使用。</p></section>
</main></body></html>"""
        return html

    @portal.get("/ios-profile.mobileconfig")
    def download_profile():
        if not profile_path.is_file():
            abort(404)
        return send_file(profile_path, mimetype="application/x-apple-aspen-config",
                         as_attachment=False, max_age=0, conditional=False)

    @portal.get("/root-ca.cer")
    def download_root_certificate():
        if not ca_cert_path.is_file():
            abort(404)
        return send_file(ca_cert_path, mimetype="application/pkix-cert",
                         as_attachment=True, download_name="KeNeng-Warehouse-Root-CA.cer",
                         max_age=0, conditional=False)

    @portal.get("/health")
    def health():
        return {"ok": True, "service": "certificate-enrollment-only"}

    return portal
