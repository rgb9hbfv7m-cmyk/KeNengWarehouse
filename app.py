"""仓库管理系统 - Tkinter + SQLite + Excel。扫码枪作为键盘输入设备使用。"""
from __future__ import annotations

import os
import shutil
import sys
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from datetime import datetime
from db import WarehouseDB, format_quantity, normalize_quantity, sum_quantities
from excel_io import make_template, import_snapshot, export_workbook
from app_paths import APP_HOME, DB_PATH, ensure_data_dirs

ensure_data_dirs()


def parse_quantity(text: str, allow_zero: bool = False) -> float:
    value = normalize_quantity(text.strip())
    if value < 0 or (not allow_zero and value <= 0):
        raise ValueError("数量必须大于 0。" if not allow_zero else "数量不能小于 0。")
    return value


def display_time() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class WarehouseApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.db = WarehouseDB(DB_PATH)
        self.title("科能仓库管理系统")
        self.geometry("1280x820")
        self.minsize(1080, 680)
        self.configure(bg="#F3F6F8")
        self._setup_style()
        self._build_header()
        self._build_tabs()
        self.refresh_all()

    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#F3F6F8")
        style.configure("Card.TFrame", background="#FFFFFF", relief="flat")
        style.configure("TLabel", background="#F3F6F8", foreground="#243746", font=("Microsoft YaHei UI", 10))
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 20, "bold"), foreground="#163B50", background="#F3F6F8")
        style.configure("Sub.TLabel", font=("Microsoft YaHei UI", 9), foreground="#6B7C87", background="#F3F6F8")
        style.configure("CardTitle.TLabel", font=("Microsoft YaHei UI", 10), foreground="#607480", background="#FFFFFF")
        style.configure("CardValue.TLabel", font=("Microsoft YaHei UI", 23, "bold"), foreground="#143D54", background="#FFFFFF")
        style.configure("TButton", font=("Microsoft YaHei UI", 10), padding=(12, 7))
        style.configure("Primary.TButton", background="#176B87", foreground="#FFFFFF")
        style.map("Primary.TButton", background=[("active", "#10536B")])
        style.configure("Treeview", font=("Microsoft YaHei UI", 9), rowheight=29, background="#FFFFFF", fieldbackground="#FFFFFF")
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"), background="#E7EEF2", foreground="#284657", padding=7)
        style.configure("TNotebook", background="#F3F6F8", borderwidth=0)
        style.configure("TNotebook.Tab", font=("Microsoft YaHei UI", 10), padding=(16, 9))
        style.map("TNotebook.Tab", background=[("selected", "#FFFFFF")], foreground=[("selected", "#176B87")])
        style.configure("TLabelframe", background="#FFFFFF", bordercolor="#DCE5EA")
        style.configure("TLabelframe.Label", background="#FFFFFF", foreground="#31566A", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("TEntry", padding=6)
        style.configure("TCombobox", padding=6)

    def _build_header(self):
        head = ttk.Frame(self, padding=(22, 16, 22, 12))
        head.pack(fill="x")
        ttk.Label(head, text="科能仓库管理系统", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="扫码入库 · 扫码出库 · 库存台账 · Excel", style="Sub.TLabel").pack(side="left", padx=(16, 0), pady=(8, 0))
        ttk.Label(head, text="本地数据库：data/warehouse.db", style="Sub.TLabel").pack(side="right", pady=(8, 0), padx=(12, 0))
        ttk.Button(head, text="刷新数据", command=self.refresh_all).pack(side="right", pady=(3, 0))

    def _build_tabs(self):
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        self.dashboard_tab = ttk.Frame(self.notebook, padding=16)
        self.in_tab = ttk.Frame(self.notebook, padding=16)
        self.out_tab = ttk.Frame(self.notebook, padding=16)
        self.inventory_tab = ttk.Frame(self.notebook, padding=16)
        self.material_tab = ttk.Frame(self.notebook, padding=16)
        self.logs_tab = ttk.Frame(self.notebook, padding=16)
        self.excel_tab = ttk.Frame(self.notebook, padding=16)
        for frame, title in [
            (self.dashboard_tab, "总览"), (self.in_tab, "扫码入库"), (self.out_tab, "扫码出库"),
            (self.inventory_tab, "库存查询"), (self.material_tab, "物料档案"),
            (self.logs_tab, "出入库日志"), (self.excel_tab, "Excel 导入导出"),
        ]:
            self.notebook.add(frame, text=title)
        self._build_dashboard()
        self._build_movement_form(self.in_tab, "入库")
        self._build_movement_form(self.out_tab, "出库")
        self._build_inventory()
        self._build_materials()
        self._build_logs()
        self._build_excel()
        self.status_var = tk.StringVar(self, value="就绪")
        ttk.Label(self, textvariable=self.status_var, anchor="w", padding=(20, 5), style="Sub.TLabel").pack(fill="x", side="bottom")

    def _build_dashboard(self):
        ttk.Label(self.dashboard_tab, text="仓库运营概况", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", pady=(0, 14))
        self.kpi_frame = ttk.Frame(self.dashboard_tab)
        self.kpi_frame.pack(fill="x")
        self.kpis = {}
        for key, title in [("material_count", "物料种类"), ("total_qty", "库存总数量"), ("location_count", "使用库位"), ("movement_count", "累计业务记录")]:
            card = ttk.Frame(self.kpi_frame, style="Card.TFrame", padding=18)
            card.pack(side="left", fill="x", expand=True, padx=(0, 12))
            ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w")
            value = ttk.Label(card, text="0", style="CardValue.TLabel")
            value.pack(anchor="w", pady=(8, 0))
            self.kpis[key] = value
        section = ttk.LabelFrame(self.dashboard_tab, text="最近出入库记录", padding=12)
        section.pack(fill="both", expand=True, pady=(18, 0))
        cols = ("time", "type", "sku", "desc", "spec", "location", "qty", "operator")
        self.recent_tree = self._make_tree(section, cols, ("业务时间", "类型", "物料号", "物料名称", "规格型号", "库位", "数量/变化", "操作人"), height=12)

    def _build_movement_form(self, parent, movement_type: str):
        ttk.Label(parent, text=f"{movement_type}操作", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", pady=(0, 4))
        ttk.Label(parent, text="将扫码枪对准条码扫码；扫码枪通常会模拟键盘输入并自动发送回车。", style="Sub.TLabel").pack(anchor="w", pady=(0, 14))
        form = ttk.LabelFrame(parent, text=f"{movement_type}信息", padding=20)
        form.pack(fill="x", anchor="n")
        widgets = {}
        labels = [
            ("sku", "物料号 / 条码", 0, 0), ("description", "物料名称", 0, 2),
            ("specification", "规格型号", 1, 0), ("quantity", "数量", 1, 2),
            ("location", "库位", 2, 0), ("occurred_at", "业务时间", 2, 2),
            ("operator", "操作人", 3, 0),
        ]
        for key, label, r, c in labels:
            ttk.Label(form, text=label).grid(row=r, column=c, sticky="w", padx=(0, 8), pady=10)
            if key == "location":
                state = "normal" if movement_type == "入库" else "readonly"
                widget = ttk.Combobox(form, width=35, state=state)
            else:
                widget = ttk.Entry(form, width=38)
            widget.grid(row=r, column=c + 1, sticky="ew", padx=(0, 28), pady=10)
            if key == "quantity":
                widget.bind("<FocusOut>", lambda e, w=widget: self._format_quantity_entry(w))
            widgets[key] = widget
        ttk.Label(form, text="备注").grid(row=4, column=0, sticky="w", padx=(0, 8), pady=10)
        note = ttk.Entry(form, width=90)
        note.grid(row=4, column=1, columnspan=3, sticky="ew", pady=10)
        widgets["note"] = note
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)
        widgets["occurred_at"].insert(0, display_time())
        widgets["operator"].insert(0, "管理员")
        widgets["sku"].bind("<Return>", lambda e, t=movement_type, w=widgets: self._lookup_for_movement(t, w))
        widgets["sku"].bind("<FocusOut>", lambda e, t=movement_type, w=widgets: self._lookup_for_movement(t, w, quiet=True))
        action_row = ttk.Frame(parent)
        action_row.pack(fill="x", pady=16)
        ttk.Button(action_row, text=f"确认{movement_type}", style="Primary.TButton", command=lambda t=movement_type, w=widgets: self._submit_movement(t, w)).pack(side="left")
        ttk.Button(action_row, text="清空", command=lambda w=widgets: self._clear_movement_form(w)).pack(side="left", padx=10)
        ttk.Label(parent, text="提示：出库必须指定有库存的库位；系统会检查可用库存，禁止负库存。", style="Sub.TLabel").pack(anchor="w", pady=(8, 0))

    def _lookup_for_movement(self, movement_type, widgets, quiet=False):
        sku = widgets["sku"].get().strip()
        if not sku:
            return
        material = self.db.get_material(sku)
        if material:
            widgets["description"].delete(0, tk.END)
            widgets["description"].insert(0, material["description"])
            widgets["specification"].delete(0, tk.END)
            widgets["specification"].insert(0, material.get("specification", ""))
            # Inbound also reads the remembered zero-stock location; outbound
            # remains restricted to locations that currently contain stock.
            locations = self.db.list_locations(
                sku, only_positive=(movement_type == "出库")
            )
            widgets["location"]["values"] = locations
            if len(locations) == 1:
                widgets["location"].set(locations[0])
            elif widgets["location"].get() not in locations:
                widgets["location"].set("")
            if not quiet:
                self.status_var.set(f"已识别物料：{sku} - {material['description']}")
        elif movement_type == "入库":
            widgets["description"].delete(0, tk.END)
            widgets["specification"].delete(0, tk.END)
            if not quiet and messagebox.askyesno("新物料提示", f"物料号 {sku} 尚未建档，是否立即创建物料档案？"):
                description = simpledialog.askstring("新建物料", f"请输入 {sku} 的物料名称：", parent=self)
                if description and description.strip():
                    try:
                        self.db.save_material(sku, description.strip())
                        widgets["description"].delete(0, tk.END)
                        widgets["description"].insert(0, description.strip())
                        widgets["location"]["values"] = self.db.list_locations()
                        self.status_var.set(f"已创建新物料档案：{sku}")
                    except Exception as exc:
                        messagebox.showerror("创建失败", str(exc))
        elif not quiet:
            messagebox.showerror("物料不存在", f"物料号 {sku} 不存在，请先在物料档案中建档。")

    @staticmethod
    def _format_quantity_entry(widget):
        raw = widget.get().strip()
        if not raw:
            return
        try:
            value = normalize_quantity(raw)
        except ValueError:
            # Leave invalid/excess-precision input untouched so submit can show its error.
            return
        widget.delete(0, tk.END)
        widget.insert(0, f"{value:.2f}")

    def _submit_movement(self, movement_type, widgets):
        sku = widgets["sku"].get().strip()
        description = widgets["description"].get().strip()
        location = widgets["location"].get().strip()
        try:
            qty = parse_quantity(widgets["quantity"].get())
            self.db.record_movement(
                sku=sku, movement_type=movement_type, quantity=qty, location=location,
                occurred_at=widgets["occurred_at"].get().strip(),
                operator=widgets["operator"].get().strip(), note=widgets["note"].get().strip(),
                description=description,
                specification=widgets["specification"].get().strip(),
            )
            messagebox.showinfo("操作成功", f"{movement_type}成功！\n物料号：{sku}\n库位：{location}\n数量：{format_quantity(qty)}")
            self._clear_movement_form(widgets)
            self.refresh_all()
            self.status_var.set(f"{movement_type}成功：{sku} / {format_quantity(qty)}")
        except Exception as exc:
            messagebox.showerror(f"{movement_type}失败", str(exc))

    def _clear_movement_form(self, widgets):
        for key, widget in widgets.items():
            widget.delete(0, tk.END)
        widgets["occurred_at"].insert(0, display_time())
        widgets["operator"].insert(0, "管理员")
        widgets["sku"].focus_set()

    def _build_inventory(self):
        top = ttk.Frame(self.inventory_tab)
        top.pack(fill="x", pady=(0, 12))
        ttk.Label(top, text="库存查询", font=("Microsoft YaHei UI", 16, "bold")).pack(side="left")
        self.inventory_search = ttk.Entry(top, width=34)
        self.inventory_search.pack(side="left", padx=(18, 8))
        self.inventory_search.bind("<Return>", lambda e: self.refresh_inventory())
        ttk.Button(top, text="查询", command=self.refresh_inventory).pack(side="left")
        ttk.Button(top, text="重置", command=self._reset_inventory_search).pack(side="left", padx=6)
        cols = ("sku", "desc", "spec", "location", "qty", "updated")
        self.inventory_tree = self._make_tree(self.inventory_tab, cols, ("物料号", "物料名称", "规格型号", "库位", "库存数量", "更新时间"), height=22)
        self.inventory_tree.bind("<Control-c>", lambda e: self.copy_selected_skus(self.inventory_tree))
        self.inventory_tree.bind("<Control-C>", lambda e: self.copy_selected_skus(self.inventory_tree))
        self.inventory_tree.bind("<Double-1>", lambda e: self.copy_sku_on_double_click(e, self.inventory_tree))
        self.inventory_summary = ttk.Label(self.inventory_tab, text="", style="Sub.TLabel")
        self.inventory_summary.pack(anchor="w", pady=(8, 0))
        ttk.Label(self.inventory_tab, text="复制物料号：Ctrl/Shift 多选后按 Ctrl+C；双击单条记录可直接复制。", style="Sub.TLabel").pack(anchor="w", pady=(3, 0))

    def _reset_inventory_search(self):
        self.inventory_search.delete(0, tk.END)
        self.refresh_inventory()

    def _build_materials(self):
        top = ttk.Frame(self.material_tab)
        top.pack(fill="x", pady=(0, 12))
        ttk.Label(top, text="物料档案", font=("Microsoft YaHei UI", 16, "bold")).pack(side="left")
        self.material_search = ttk.Entry(top, width=34)
        self.material_search.pack(side="left", padx=(18, 8))
        self.material_search.bind("<Return>", lambda e: self.refresh_materials())
        ttk.Button(top, text="查询", command=self.refresh_materials).pack(side="left")
        ttk.Button(top, text="新增物料", style="Primary.TButton", command=self._add_material).pack(side="right")
        ttk.Button(top, text="编辑选中", command=self._edit_material).pack(side="right", padx=8)
        cols = ("sku", "desc", "spec", "created", "updated")
        self.material_tree = self._make_tree(self.material_tab, cols, ("物料号", "物料名称", "规格型号", "建档时间", "更新时间"), height=22)
        self.material_tree.bind("<Control-c>", lambda e: self.copy_selected_skus(self.material_tree))
        self.material_tree.bind("<Control-C>", lambda e: self.copy_selected_skus(self.material_tree))
        self.material_tree.bind("<Double-1>", lambda e: self.copy_sku_on_double_click(e, self.material_tree))
        ttk.Label(self.material_tab, text="复制物料号：Ctrl/Shift 多选后按 Ctrl+C；双击单条记录可直接复制。修改档案请先选中，再点击“编辑选中”。", style="Sub.TLabel").pack(anchor="w", pady=(8, 0))

    def _add_material(self):
        self._material_dialog()

    def _edit_material(self):
        selected = self.material_tree.selection()
        if not selected:
            messagebox.showwarning("提示", "请先选择一条物料档案。")
            return
        values = self.material_tree.item(selected[0], "values")
        self._material_dialog(values[0], values[1], values[2])

    def _material_dialog(self, sku="", description="", specification=""):
        win = tk.Toplevel(self)
        win.title("编辑物料档案" if sku else "新增物料档案")
        win.geometry("480x280")
        win.transient(self)
        win.grab_set()
        body = ttk.Frame(win, padding=22)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="物料号").grid(row=0, column=0, sticky="w", pady=10)
        sku_entry = ttk.Entry(body, width=34)
        sku_entry.grid(row=0, column=1, pady=10)
        sku_entry.insert(0, sku)
        if sku:
            sku_entry.configure(state="readonly")
        ttk.Label(body, text="物料名称").grid(row=1, column=0, sticky="w", pady=10)
        desc_entry = ttk.Entry(body, width=38)
        desc_entry.grid(row=1, column=1, pady=10)
        desc_entry.insert(0, description)
        ttk.Label(body, text="规格型号").grid(row=2, column=0, sticky="w", pady=10)
        spec_entry = ttk.Entry(body, width=38)
        spec_entry.grid(row=2, column=1, pady=10)
        spec_entry.insert(0, specification)
        def save():
            try:
                self.db.save_material(sku_entry.get(), desc_entry.get(), spec_entry.get())
                win.destroy()
                self.refresh_all()
            except Exception as exc:
                messagebox.showerror("保存失败", str(exc), parent=win)
        ttk.Button(body, text="保存", style="Primary.TButton", command=save).grid(row=3, column=1, sticky="e", pady=14)

    def _build_logs(self):
        top = ttk.Frame(self.logs_tab)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="出入库日志", font=("Microsoft YaHei UI", 16, "bold")).grid(row=0, column=0, padx=(0, 12))
        ttk.Label(top, text="物料号/名称").grid(row=0, column=1, padx=4)
        self.log_sku = ttk.Entry(top, width=22)
        self.log_sku.grid(row=0, column=2, padx=4)
        ttk.Label(top, text="类型").grid(row=0, column=3, padx=4)
        self.log_type = ttk.Combobox(
            top, state="readonly",
            values=["全部", "入库", "出库", "撤销", "导入调整", "库位调整"], width=12,
        )
        self.log_type.set("全部")
        self.log_type.grid(row=0, column=4, padx=4)
        ttk.Label(top, text="开始日期").grid(row=0, column=5, padx=4)
        self.log_from = ttk.Entry(top, width=12)
        self.log_from.grid(row=0, column=6, padx=4)
        ttk.Label(top, text="结束日期").grid(row=0, column=7, padx=4)
        self.log_to = ttk.Entry(top, width=12)
        self.log_to.grid(row=0, column=8, padx=4)
        ttk.Button(top, text="查询", command=self.refresh_logs).grid(row=0, column=9, padx=8)

        self.log_checked_ids: set[int] = set()
        actions = ttk.Frame(self.logs_tab)
        actions.pack(fill="x", pady=(0, 8))
        ttk.Button(actions, text="全选当前结果", command=self._select_all_log_rows).pack(side="left")
        ttk.Button(actions, text="清空勾选", command=self._clear_log_selection).pack(side="left", padx=8)
        ttk.Button(
            actions, text="撤销勾选记录", style="Primary.TButton",
            command=self._reverse_selected_movements,
        ).pack(side="left", padx=(0, 12))
        self.log_selection_label = ttk.Label(actions, text="已勾选 0 条可撤销记录", style="Sub.TLabel")
        self.log_selection_label.pack(side="left")
        ttk.Label(
            self.logs_tab,
            text="仅可撤销普通入库/出库。可勾选任意历史记录；撤销后原行标记为“已撤销”，直接回退当前库存数量，不新增流水行。若撤销入库会导致当前库存为负数，系统会拒绝本次操作。",
            style="Sub.TLabel", wraplength=1120,
        ).pack(anchor="w", pady=(0, 8))

        cols = ("check", "id", "time", "type", "sku", "desc", "spec", "location",
                "qty", "delta", "before", "after", "operator", "note", "status")
        headings = ("选择", "ID", "业务时间", "类型", "物料号", "物料名称", "规格型号",
                    "库位", "数量", "库存变化", "变化前", "变化后", "操作人", "备注", "状态")
        self.logs_tree = self._make_tree(self.logs_tab, cols, headings, height=18)
        self.logs_tree.column("check", width=58, minwidth=58, stretch=False)
        self.logs_tree.column("id", width=62, minwidth=55, stretch=False)
        self.logs_tree.column("status", width=82, minwidth=75, stretch=False)
        self.logs_tree.bind("<Button-1>", self._on_log_checkbox_click, add="+")
        self.logs_tree.tag_configure("reversed", foreground="#87949B")
        self.logs_tree.tag_configure("reversal", foreground="#176B87")

    def _on_log_checkbox_click(self, event):
        if self.logs_tree.identify_region(event.x, event.y) != "cell":
            return
        if self.logs_tree.identify_column(event.x) != "#1":
            return
        item_id = self.logs_tree.identify_row(event.y)
        if not item_id:
            return "break"
        values = self.logs_tree.item(item_id, "values")
        if len(values) < 15:
            return "break"
        movement_id = int(values[1])
        movement_type = str(values[3])
        status = str(values[-1])
        if movement_type not in ("入库", "出库") or status != "正常":
            return "break"
        if movement_id in self.log_checked_ids:
            self.log_checked_ids.remove(movement_id)
            checked = "☐"
        else:
            self.log_checked_ids.add(movement_id)
            checked = "☑"
        self.logs_tree.set(item_id, "check", checked)
        self._update_log_selection_label()
        return "break"

    def _update_log_selection_label(self):
        count = len(self.log_checked_ids)
        if hasattr(self, "log_selection_label"):
            self.log_selection_label.configure(text=f"已勾选 {count} 条可撤销记录")

    def _select_all_log_rows(self):
        self.log_checked_ids.clear()
        for item_id in self.logs_tree.get_children():
            values = self.logs_tree.item(item_id, "values")
            if len(values) >= 15 and values[3] in ("入库", "出库") and values[-1] == "正常":
                movement_id = int(values[1])
                self.log_checked_ids.add(movement_id)
                self.logs_tree.set(item_id, "check", "☑")
            else:
                self.logs_tree.set(item_id, "check", "—")
        self._update_log_selection_label()

    def _clear_log_selection(self):
        self.log_checked_ids.clear()
        for item_id in self.logs_tree.get_children():
            values = self.logs_tree.item(item_id, "values")
            if len(values) >= 15:
                check = "☐" if values[3] in ("入库", "出库") and values[-1] == "正常" else "—"
                self.logs_tree.set(item_id, "check", check)
        self._update_log_selection_label()

    def _reverse_selected_movements(self):
        movement_ids = sorted(self.log_checked_ids)
        if not movement_ids:
            messagebox.showwarning("未选择记录", "请先勾选需要撤销的入库/出库记录。")
            return

        summaries = []
        selected_set = set(movement_ids)
        for item_id in self.logs_tree.get_children():
            values = self.logs_tree.item(item_id, "values")
            if len(values) >= 15 and int(values[1]) in selected_set:
                summaries.append(
                    f"#{values[1]}  {values[3]}  {values[4]}  {values[5]}  {values[8]}"
                )
        preview = "\n".join(summaries[:12])
        if len(summaries) > 12:
            preview += f"\n……另有 {len(summaries) - 12} 条"
        if not preview:
            preview = "选中记录已不在当前列表中，请重新查询后再操作。"
            messagebox.showwarning("记录不可见", preview)
            return

        reason = simpledialog.askstring(
            "填写撤销原因", "请输入撤销原因（必填）：", parent=self,
            initialvalue="误入库/误出库",
        )
        if reason is None:
            return
        reason = reason.strip()
        if not reason:
            messagebox.showwarning("缺少撤销原因", "撤销原因不能为空。")
            return

        confirm_text = (
            f"即将撤销 {len(movement_ids)} 条出入库记录：\n\n{preview}\n\n"
            "程序会按所选记录的数量变化反向调整当前库存；原始行保留并标记为“已撤销”，"
            "撤销时间、操作人和原因写入原记录，不会新增任何流水行。\n\n是否继续？"
        )
        if not messagebox.askyesno("确认批量撤销", confirm_text, parent=self):
            return

        try:
            result = self.db.reverse_movements(
                movement_ids, operator="电脑端", reason=reason,
            )
            self.log_checked_ids.clear()
            self.refresh_all()
            messagebox.showinfo(
                "撤销完成",
                f"已撤销 {result['selected_count']} 条原始出入库记录，"
                f"已回退涉及 {result['sku_count']} 种物料的当前库存数量。\n"
                "原记录已标记为“已撤销”，没有新增流水行。",
                parent=self,
            )
            self.status_var.set(
                f"撤销完成：{result['selected_count']} 条记录，原因：{reason}"
            )
        except Exception as exc:
            messagebox.showerror(
                "撤销失败",
                f"本次撤销未生效，库存和记录均未修改。\n\n{exc}",
                parent=self,
            )

    def _build_excel(self):
        ttk.Label(self.excel_tab, text="Excel 数据交换", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", pady=(0, 6))
        ttk.Label(self.excel_tab, text="支持按物料号、物料名称、规格型号、数量、库位导入库存；导出当前库存、物料档案和出入库日志。", style="Sub.TLabel").pack(anchor="w", pady=(0, 18))
        card = ttk.LabelFrame(self.excel_tab, text="库存导入", padding=20)
        card.pack(fill="x", pady=(0, 16))
        ttk.Label(card, text="导入规则：数量为本次新增数量，与当前库存累加；填写 0 表示数量不变。库位按本次 Excel 的最新清单覆盖；未列出的旧库位库存会转移到该物料第一条导入库位。", wraplength=1000).pack(anchor="w", pady=(0, 12))
        row = ttk.Frame(card)
        row.pack(anchor="w")
        ttk.Button(row, text="下载导入模板", command=self._download_template).pack(side="left")
        ttk.Button(row, text="选择 Excel 并导入", style="Primary.TButton", command=self._import_excel).pack(side="left", padx=10)
        export_card = ttk.LabelFrame(self.excel_tab, text="数据导出与备份", padding=20)
        export_card.pack(fill="x", pady=(0, 16))
        ttk.Label(export_card, text="导出文件包含：当前库存、物料档案、出入库日志三个工作表。", style="Sub.TLabel").pack(anchor="w", pady=(0, 12))
        row2 = ttk.Frame(export_card)
        row2.pack(anchor="w")
        ttk.Button(row2, text="导出 Excel", style="Primary.TButton", command=self._export_excel).pack(side="left")
        ttk.Button(row2, text="备份数据库文件", command=self._backup_database).pack(side="left", padx=10)
        note = ttk.LabelFrame(self.excel_tab, text="字段说明", padding=16)
        note.pack(fill="x")
        ttk.Label(note, text="必需列：物料号、物料名称、数量、库位；规格型号为可选列。数量为累加值：填 5 表示增加 5，填 0 表示只更新库位、不改变库存。一个物料号可以有多个新库位；未列出的旧库位会被替换，其原有库存转移到该物料第一条导入库位。旧版“描述”列仍可导入。", wraplength=1000).pack(anchor="w")

    def _make_tree(self, parent, columns, headings, height=15):
        wrap = ttk.Frame(parent)
        wrap.pack(fill="both", expand=True)
        tree = ttk.Treeview(wrap, columns=columns, show="headings", height=height, selectmode="extended")
        ybar = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        xbar = ttk.Scrollbar(wrap, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        for col, heading in zip(columns, headings):
            tree.heading(col, text=heading)
            width = 110
            if col == "check":
                width = 58
            elif col in ("desc", "note", "spec"):
                width = 190
            elif col == "status":
                width = 82
            elif col == "id":
                width = 62
            elif col in ("time", "occurred_at", "created", "updated"):
                width = 155
            tree.column(col, width=width, minwidth=70, anchor="center")
        return tree

    def refresh_all(self):
        self.refresh_dashboard()
        self.refresh_inventory()
        self.refresh_materials()
        self.refresh_logs()
        if hasattr(self, "status_var"):
            self.status_var.set(f"数据已刷新：{display_time()}")

    def copy_selected_skus(self, tree):
        """Copy the first-column SKU values from one or more selected rows."""
        selected = tree.selection()
        skus = []
        seen = set()
        for item_id in selected:
            values = tree.item(item_id, "values")
            if not values:
                continue
            sku = str(values[0]).strip()
            if sku and sku not in seen:
                seen.add(sku)
                skus.append(sku)
        if not skus:
            self.status_var.set("请先选择要复制的物料记录。")
            return "break"
        text = "\n".join(skus)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status_var.set(f"已复制 {len(skus)} 个物料号。")
        return "break"

    def copy_sku_on_double_click(self, event, tree):
        item_id = tree.identify_row(event.y)
        if not item_id:
            return "break"
        tree.selection_set(item_id)
        return self.copy_selected_skus(tree)

    def refresh_dashboard(self):
        stats = self.db.dashboard_stats()
        self.kpis["material_count"].configure(text=str(stats["material_count"]))
        self.kpis["total_qty"].configure(text=format_quantity(stats["total_qty"]))
        self.kpis["location_count"].configure(text=str(stats["location_count"]))
        self.kpis["movement_count"].configure(text=str(stats["movement_count"]))
        self._clear_tree(self.recent_tree)
        for r in stats["recent"]:
            self.recent_tree.insert("", "end", values=(
                r["occurred_at"], r["movement_type"], r["sku"], r["description_snapshot"],
                r.get("specification_snapshot", ""), r["location"], self._movement_display_qty(r), r["operator"],
            ))

    @staticmethod
    def _movement_display_qty(row):
        if row["movement_type"] == "入库":
            return "+" + format_quantity(row["quantity"])
        if row["movement_type"] == "出库":
            return "-" + format_quantity(row["quantity"])
        return ("+" if row["delta_qty"] > 0 else "") + format_quantity(row["delta_qty"])

    @staticmethod
    def _clear_tree(tree):
        for item in tree.get_children():
            tree.delete(item)

    def refresh_inventory(self):
        if not hasattr(self, "inventory_tree"):
            return
        rows = self.db.list_inventory(self.inventory_search.get())
        self._clear_tree(self.inventory_tree)
        total = sum_quantities(r["quantity"] for r in rows)
        for r in rows:
            self.inventory_tree.insert("", "end", values=(r["sku"], r["description"], r.get("specification", ""), r["location"], format_quantity(r["quantity"]), r["updated_at"]))
        self.inventory_summary.configure(text=f"共 {len(rows)} 条物料-库位库存记录；合计库存数量：{format_quantity(total)}")

    def refresh_materials(self):
        if not hasattr(self, "material_tree"):
            return
        rows = self.db.list_materials(self.material_search.get())
        self._clear_tree(self.material_tree)
        for r in rows:
            self.material_tree.insert("", "end", values=(r["sku"], r["description"], r.get("specification", ""), r["created_at"], r["updated_at"]))

    def refresh_logs(self):
        if not hasattr(self, "logs_tree"):
            return
        self.log_checked_ids.clear()
        rows = self.db.list_movements(
            sku=self.log_sku.get(), movement_type=self.log_type.get(),
            date_from=self.log_from.get(), date_to=self.log_to.get(),
        )
        self._clear_tree(self.logs_tree)
        for r in rows:
            reversed_at = str(r.get("reversed_at") or "").strip()
            is_reversal = r["movement_type"] == "撤销"
            if reversed_at:
                status = "已撤销"
                check = "—"
                tags = ("reversed",)
            elif is_reversal:
                status = "冲销流水"
                check = "—"
                tags = ("reversal",)
            elif r["movement_type"] in ("入库", "出库"):
                status = "正常"
                check = "☐"
                tags = ()
            else:
                status = "不可撤销"
                check = "—"
                tags = ()
            display_note = str(r.get("note") or "")
            reversal_reason = str(r.get("reversal_reason") or "").strip()
            if reversed_at and reversal_reason:
                display_note = (display_note + "；" if display_note else "") + f"撤销原因：{reversal_reason}"
            self.logs_tree.insert(
                "", "end", iid=f"movement-{r['id']}", tags=tags,
                values=(
                    check, r["id"], r["occurred_at"], r["movement_type"], r["sku"],
                    r["description_snapshot"], r.get("specification_snapshot", ""),
                    r["location"], format_quantity(r["quantity"]), self._movement_display_qty(r),
                    format_quantity(r["balance_before"]), format_quantity(r["balance_after"]),
                    r["operator"], display_note, status,
                ),
            )
        self._update_log_selection_label()

    def _download_template(self):
        path = filedialog.asksaveasfilename(
            title="保存 Excel 导入模板", defaultextension=".xlsx",
            initialfile="仓库库存导入模板.xlsx", filetypes=[("Excel 工作簿", "*.xlsx")],
        )
        if not path:
            return
        try:
            make_template(path)
            messagebox.showinfo("完成", f"模板已保存：\n{path}")
        except Exception as exc:
            messagebox.showerror("生成失败", str(exc))

    def _import_excel(self):
        path = filedialog.askopenfilename(title="选择库存 Excel 文件", filetypes=[("Excel 工作簿", "*.xlsx")])
        if not path:
            return
        confirm_text = (
            "请确认导入规则：\n"
            "1. 数量按累加模式处理：填写 5 表示在当前库存上增加 5，填写 0 表示不改变数量。\n"
            "2. 对于 Excel 中出现的物料号，库位按本次文件清单更新为最新库位。\n"
            "3. 未列出的旧库位，其现存数量会转移到该物料第一条导入库位，不会丢失或清零。\n"
            "4. 文件中未出现的其他物料不会修改。\n\n是否继续？"
        )
        if not messagebox.askyesno("确认导入", confirm_text):
            return
        try:
            count, _ = import_snapshot(path, self.db)
            self.refresh_all()
            messagebox.showinfo("导入完成", f"成功处理 {count} 条库存记录。\n数量累加与库位更新已完成；请在“出入库日志”中查看导入调整和库位调整记录。")
            self.status_var.set(f"Excel 导入完成：{count} 条")
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc))

    def _export_excel(self):
        path = filedialog.asksaveasfilename(
            title="导出仓库数据", defaultextension=".xlsx",
            initialfile=f"仓库数据_{datetime.now():%Y%m%d_%H%M%S}.xlsx",
            filetypes=[("Excel 工作簿", "*.xlsx")],
        )
        if not path:
            return
        try:
            export_workbook(path, self.db)
            messagebox.showinfo("导出完成", f"数据已导出：\n{path}")
            self.status_var.set("Excel 导出完成")
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc))

    def _backup_database(self):
        path = filedialog.asksaveasfilename(
            title="备份数据库", defaultextension=".db",
            initialfile=f"warehouse_backup_{datetime.now():%Y%m%d_%H%M%S}.db",
            filetypes=[("SQLite 数据库", "*.db"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            # Use SQLite's backup API so the backup is consistent even if the app is open.
            import sqlite3
            src = sqlite3.connect(DB_PATH)
            dst = sqlite3.connect(path)
            with dst:
                src.backup(dst)
            dst.close()
            src.close()
            messagebox.showinfo("备份完成", f"数据库备份已保存：\n{path}")
        except Exception as exc:
            messagebox.showerror("备份失败", str(exc))


if __name__ == "__main__":
    app = WarehouseApp()
    app.mainloop()
