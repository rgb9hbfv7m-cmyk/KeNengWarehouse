"""科能仓库管理系统 Windows launcher: HTTPS inventory app + HTTP certificate enrollment only."""
from __future__ import annotations

import logging
import shutil
import socket
import sys
import threading
import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from werkzeug.serving import make_server

from app import WarehouseApp
from certificate_portal import create_certificate_portal
from mobile_server import app as mobile_app, db as mobile_db
from tls_manager import create_server_ssl_context, ensure_tls_material
from app_paths import APP_HOME, DB_PATH, LOG_DIR, ensure_data_dirs


ensure_data_dirs()
logging.basicConfig(
    filename=LOG_DIR / "server.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    encoding="utf-8",
)
LOGGER = logging.getLogger("keneng.launcher")


def detect_lan_ip() -> str:
    """Return the IPv4 selected by the local routing table for LAN access."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        address = sock.getsockname()[0]
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass
    finally:
        sock.close()

    try:
        addresses = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for item in addresses:
            address = item[4][0]
            if address and not address.startswith("127."):
                return address
    except OSError:
        pass
    raise RuntimeError("无法识别电脑局域网 IPv4 地址。请确认电脑已连接仓库 Wi-Fi/局域网。")


class WarehouseLauncher:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("科能仓库管理系统")
        self.root.geometry("700x560")
        self.root.minsize(640, 520)
        self.root.configure(bg="#F3F6F8")
        self.server = None
        self.server_thread: threading.Thread | None = None
        self.bootstrap_server = None
        self.bootstrap_thread: threading.Thread | None = None
        self.server_url = ""
        self.setup_url = ""
        self.profile_path: Path | None = None
        self.status_var = tk.StringVar(value="正在启动服务…")
        self.url_var = tk.StringVar(value="正在获取电脑局域网地址…")
        self.setup_url_var = tk.StringVar(value="正在准备 iPhone 首次设置地址…")
        self.fingerprint_var = tk.StringVar(value="证书指纹：启动后显示（请与手机设置页的 SHA-256 指纹核对）")
        self._configure_style()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(120, self.start_server)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("App.TFrame", background="#F3F6F8")
        style.configure("Title.TLabel", background="#F3F6F8", foreground="#163B50",
                        font=("Microsoft YaHei UI", 21, "bold"))
        style.configure("Info.TLabel", background="#F3F6F8", foreground="#536875",
                        font=("Microsoft YaHei UI", 10))
        style.configure("Status.TLabel", background="#F3F6F8", foreground="#176B49",
                        font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("TButton", font=("Microsoft YaHei UI", 10), padding=(10, 7))
        style.configure(
            "Primary.TButton",
            font=("Microsoft YaHei UI", 10, "bold"),
            padding=(14, 10),
            background="#176B49",
            foreground="#FFFFFF",
            borderwidth=0,
        )
        style.map(
            "Primary.TButton",
            background=[("disabled", "#AABAB3"), ("active", "#12593C"), ("!disabled", "#176B49")],
            foreground=[("disabled", "#F4F7F5"), ("!disabled", "#FFFFFF")],
        )

    @staticmethod
    def _url_entry(parent, variable: tk.StringVar) -> tk.Entry:
        box = tk.Frame(parent, bg="white", highlightbackground="#D3E0E6", highlightthickness=1)
        box.pack(fill="x", pady=(5, 8))
        entry = tk.Entry(box, textvariable=variable, state="readonly", readonlybackground="white",
                         relief="flat", font=("Consolas", 12), justify="center")
        entry.pack(fill="x", padx=10, pady=11)
        return entry

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, style="App.TFrame", padding=22)
        outer.pack(fill="both", expand=True)
        # The primary entry opens the full Windows desktop warehouse application.
        # The HTTPS address below is reserved for phone scanning only.
        header = ttk.Frame(outer, style="App.TFrame")
        header.pack(fill="x", pady=(2, 10))
        ttk.Label(header, text="科能仓库管理系统", style="Title.TLabel").pack(
            side="left", anchor="w"
        )
        self.enter_button = ttk.Button(
            header,
            text="进入仓库管理系统",
            style="Primary.TButton",
            command=self.open_desktop,
            state="normal",
        )
        self.enter_button.pack(side="right", anchor="e", padx=(12, 0), ipady=3)

        ttk.Label(outer, text="手机与电脑连接同一 Wi-Fi / 局域网。日常扫码和库存操作请使用 HTTPS 地址。",
                  style="Info.TLabel", wraplength=640).pack(anchor="w", pady=(0, 6))

        ttk.Label(outer, text="手机日常访问地址（HTTPS）", style="Info.TLabel").pack(anchor="w")
        self._url_entry(outer, self.url_var)
        buttons = ttk.Frame(outer, style="App.TFrame")
        buttons.pack(fill="x", pady=(0, 10))
        self.copy_button = ttk.Button(buttons, text="复制 HTTPS 地址", command=self.copy_url, state="disabled")
        self.copy_button.pack(side="left", expand=True, fill="x", padx=(0, 5))
        self.open_button = ttk.Button(buttons, text="打开手机扫码网页", command=self.open_local, state="disabled")
        self.open_button.pack(side="left", expand=True, fill="x", padx=(5, 0))

        ttk.Separator(outer).pack(fill="x", pady=7)
        ttk.Label(outer, text="iPhone 首次设置地址（HTTP，仅用于下载证书）", style="Info.TLabel").pack(anchor="w")
        self._url_entry(outer, self.setup_url_var)
        ttk.Label(outer, textvariable=self.fingerprint_var, style="Info.TLabel",
                  wraplength=640).pack(anchor="w", pady=(0, 6))
        setup_buttons = ttk.Frame(outer, style="App.TFrame")
        setup_buttons.pack(fill="x", pady=(0, 8))
        self.copy_setup_button = ttk.Button(setup_buttons, text="复制 iPhone 设置地址",
                                            command=self.copy_setup_url, state="disabled")
        self.copy_setup_button.pack(side="left", expand=True, fill="x", padx=(0, 5))
        self.open_setup_button = ttk.Button(setup_buttons, text="本机查看设置说明",
                                            command=self.open_setup_page, state="disabled")
        self.open_setup_button.pack(side="left", expand=True, fill="x", padx=(5, 0))
        self.export_button = ttk.Button(setup_buttons, text="导出 iPhone 证书文件",
                                        command=self.export_profile, state="disabled")
        self.export_button.pack(side="left", expand=True, fill="x", padx=(5, 0))

        self.status_label = ttk.Label(outer, textvariable=self.status_var, style="Status.TLabel", wraplength=640)
        self.status_label.pack(anchor="w", pady=(5, 8))
        ttk.Label(
            outer,
            text=("iPhone 首次使用：用 Safari 打开上方 HTTP 设置地址，下载并安装描述文件；再到「设置 > 通用 > 关于本机 > 证书信任设置」开启根证书完全信任。\n"
                  "HTTP 设置页只提供公开证书文件，不提供库存查询或入出库接口。证书信任完成后，再打开 HTTPS 地址。"),
            style="Info.TLabel", wraplength=640, justify="left",
        ).pack(anchor="w", pady=(0, 10))

        ttk.Separator(outer).pack(fill="x", pady=7)
        lower = ttk.Frame(outer, style="App.TFrame")
        lower.pack(fill="x")
        ttk.Label(
            lower,
            text="电脑端：点击右上角绿色按钮进入完整仓库管理界面；手机端：使用上方 HTTPS 地址进行扫码操作。",
            style="Info.TLabel", wraplength=640, justify="left",
        ).pack(side="left", fill="x", expand=True)

    def start_server(self) -> None:
        if self.server is not None:
            return
        try:
            # Prevent the desktop UI and phone API from silently opening different DB files.
            desktop_db_path = DB_PATH.resolve()
            mobile_db_path = mobile_db.db_path.resolve()
            if desktop_db_path != mobile_db_path:
                raise RuntimeError(
                    "电脑端与手机端数据库路径不一致："
                    f"{desktop_db_path} / {mobile_db_path}"
                )
            LOGGER.info("Shared desktop/mobile SQLite database: %s", desktop_db_path)
            lan_ip = detect_lan_ip()
            tls_files = ensure_tls_material(APP_HOME, lan_ip)
            ssl_context = create_server_ssl_context(tls_files["server_cert"], tls_files["server_key"])
        except Exception as exc:
            LOGGER.exception("Unable to prepare local HTTPS certificate")
            self.status_var.set("HTTPS 证书准备失败")
            messagebox.showerror("启动失败", f"无法创建 HTTPS 证书。\n\n{exc}\n\n详细信息见 logs\\server.log。",
                                 parent=self.root)
            return

        last_error: Exception | None = None
        for port in range(5000, 5011):
            try:
                self.server = make_server("0.0.0.0", port, mobile_app,
                                          threaded=True, ssl_context=ssl_context)
                self.server_url = f"https://{lan_ip}:{port}"
                break
            except OSError as exc:
                last_error = exc
            except Exception as exc:
                last_error = exc
                break

        if self.server is None:
            LOGGER.exception("Unable to start HTTPS warehouse service", exc_info=last_error)
            self.status_var.set("HTTPS 服务启动失败")
            messagebox.showerror(
                "启动失败",
                "无法启动仓库 HTTPS 服务。请检查端口 5000–5010 是否被占用，以及 Windows 防火墙设置。\n\n"
                f"详细信息见 logs\\server.log。\n{last_error or ''}", parent=self.root,
            )
            return

        self.server_thread = threading.Thread(target=self.server.serve_forever,
                                              name="WarehouseHttpsServer", daemon=True)
        self.server_thread.start()

        portal = create_certificate_portal(
            tls_files["profile"], tls_files["ca_cert"], self.server_url, str(tls_files["fingerprint"])
        )
        bootstrap_error = None
        for port in range(5100, 5111):
            try:
                self.bootstrap_server = make_server("0.0.0.0", port, portal, threaded=True)
                self.setup_url = f"http://{lan_ip}:{port}/"
                break
            except OSError as exc:
                bootstrap_error = exc
            except Exception as exc:
                bootstrap_error = exc
                break

        if self.bootstrap_server is not None:
            self.bootstrap_thread = threading.Thread(target=self.bootstrap_server.serve_forever,
                                                     name="WarehouseCertificatePortal", daemon=True)
            self.bootstrap_thread.start()
            self.setup_url_var.set(self.setup_url)
            self.copy_setup_button.configure(state="normal")
            self.open_setup_button.configure(state="normal")
        else:
            LOGGER.warning("Certificate portal could not start: %s", bootstrap_error)
            self.setup_url_var.set("引导服务端口不可用，请点击“导出 iPhone 证书文件”")

        self.url_var.set(self.server_url)
        self.copy_button.configure(state="normal")
        self.open_button.configure(state="normal")
        self.enter_button.configure(state="normal")
        self.export_button.configure(state="normal")
        self.profile_path = Path(tls_files["profile"])
        self.fingerprint_var.set(f"根证书 SHA-256 指纹（请与手机设置页核对）：{tls_files['fingerprint']}")
        self.status_var.set("HTTPS 服务已启动。iPhone 首次使用请先安装并信任本机证书。")
        LOGGER.info("Warehouse HTTPS service started at %s", self.server_url)
        LOGGER.info("Certificate enrollment portal: %s", self.setup_url or bootstrap_error)
        LOGGER.info("Local CA SHA-256 fingerprint: %s", tls_files["fingerprint"])

    def copy_url(self) -> None:
        if not self.server_url:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.server_url)
        self.status_var.set("HTTPS 访问地址已复制。")

    def copy_setup_url(self) -> None:
        if not self.setup_url:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.setup_url)
        self.status_var.set("iPhone 首次设置地址已复制。")

    def open_local(self) -> None:
        """Open the same HTTPS entry URL shown to phones in the default browser.

        Use server_url instead of a hard-coded loopback URL so the browser host
        matches the IP SAN in the generated certificate.
        """
        if not self.server_url:
            self.status_var.set("仓库 HTTPS 服务尚未就绪，请稍候。")
            return
        try:
            opened = webbrowser.open(self.server_url, new=2)
            if opened:
                self.status_var.set("已在默认浏览器中打开手机扫码网页。")
            else:
                self.status_var.set("浏览器未能自动打开手机扫码网页，请复制上方 HTTPS 地址手动访问。")
        except Exception as exc:
            LOGGER.exception("Unable to open warehouse web interface")
            messagebox.showerror("打开失败", f"无法打开仓库管理网页：\n{exc}", parent=self.root)

    def open_setup_page(self) -> None:
        if self.setup_url:
            webbrowser.open(self.setup_url)

    def export_profile(self) -> None:
        if not self.profile_path or not self.profile_path.is_file():
            messagebox.showerror("导出失败", "证书配置文件尚未生成。", parent=self.root)
            return
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出 iPhone 信任配置文件",
            initialfile="KeNeng-Warehouse-Root-CA.mobileconfig",
            defaultextension=".mobileconfig",
            filetypes=[("Apple Configuration Profile", "*.mobileconfig"), ("All files", "*.*")],
        )
        if not destination:
            return
        try:
            shutil.copy2(self.profile_path, destination)
            self.status_var.set(f"证书配置文件已导出：{destination}")
            messagebox.showinfo(
                "导出成功",
                "请通过 AirDrop、企业微信文件传输或 USB 将 .mobileconfig 文件发送到 iPhone。\n"
                "安装后还需在「设置 > 通用 > 关于本机 > 证书信任设置」开启根证书完全信任。",
                parent=self.root,
            )
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)

    def open_desktop(self) -> None:
        """Open the full Tkinter warehouse manager, not the phone scanning page.

        The launcher and HTTPS services stay alive in the background. When the
        desktop manager is closed, the launcher window is restored.
        """
        if getattr(self, "_desktop_open", False):
            return
        self._desktop_open = True
        self.status_var.set("正在打开电脑端仓库管理界面…")
        self.root.withdraw()
        try:
            desktop = WarehouseApp()
            self._desktop_window = desktop
            desktop.mainloop()
        except Exception as exc:
            LOGGER.exception("Desktop UI failed")
            try:
                messagebox.showerror("打开仓库管理系统失败", str(exc), parent=self.root)
            except tk.TclError:
                pass
        finally:
            self._desktop_window = None
            self._desktop_open = False
            try:
                if self.root.winfo_exists():
                    self.status_var.set("电脑端管理界面已关闭；手机扫码服务仍在运行。")
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
            except tk.TclError:
                pass

    def close(self) -> None:
        for server in (self.bootstrap_server, self.server):
            if server is not None:
                try:
                    server.shutdown()
                    server.server_close()
                except Exception:
                    LOGGER.exception("Server shutdown failed")
        self.bootstrap_server = None
        self.server = None
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    WarehouseLauncher().run()
