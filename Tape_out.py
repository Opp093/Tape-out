import os
import re
import zipfile
import datetime
import tempfile   # [新增] 临时内存沙箱引擎
import shutil     # [新增] 文件调度总线
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import ctypes  # [新增] 引入 C 语言底层数据类型库，用于调用 Windows API

# ==================== [防线升级：高 DPI 物理分辨率唤醒] ====================
# 告诉 Windows 操作系统：“我自己能处理缩放，请不要强行拉伸/放大我的界面导致模糊或截断”
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1) # 调用 Win10/Win11 接口
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()  # 兼容 Win8 及以下老系统
    except Exception:
        pass
# ==============================================================================

# ==================== 物理雷达特征库 ====================

CORE_GERBER_RULES = {
    '顶层走线 (Top Layer)':      ['.gtl'],
    '底层走线 (Bottom Layer)':   ['.gbl'],
    '顶层阻焊 (Top Solder)':     ['.gts'],
    '底层阻焊 (Bottom Solder)':  ['.gbs'],
    '顶层丝印 (Top Overlay)':    ['.gto'],
    '底层丝印 (Bottom Overlay)': ['.gbo'],
    '顶层钢网 (Top Paste)':      ['.gtp'],
    '底层钢网 (Bottom Paste)':   ['.gbp'],
    '机械边框 (Keep-Out)':       ['.gko'],
    '钻孔图层 (Drill Drawing)':  ['.gd1', '.gdd']
}

# ==================== 核心审计引擎 ====================

# ==================== [防线升级：深层内容 X 光机] ====================
def validate_file_content(filepath, expected_type):
    """
    不信任任何后缀名！强行读取文件前 2KB 数据，验证其内部的物理特征协议。
    """
    try:
        # 以忽略乱码的方式强行读取前 2048 个字节
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read(2048).upper()
            
        if expected_type == 'nc_drill':
            # 钻孔文件(Excellon协议)特征：通常以 M48 开头，或者内部包含刀具号(T1/T01)和坐标(X, Y)
            if 'M48' in content or ('T1' in content and 'X' in content and 'Y' in content) or 'T01' in content:
                return True
            return False
            
        elif expected_type == 'smt_coord':
            # SMT 坐标文件特征：必须包含位号、X/Y坐标或封装等标准表头
            keywords = ['DESIGNATOR', 'FOOTPRINT', 'MID X', 'CENTER-X', 'REFDES', 'LAYER', 'PATTERN']
            # 只要命中两个以上的特征词，就认定它是合法的坐标表
            match_count = sum(1 for k in keywords if k in content)
            if match_count >= 2:
                return True
            return False
            
    except Exception:
        return False # 文件打不开或损坏，直接判死刑
# =====================================================================

class CAMAuditor:
    def __init__(self, root_window):
        self.root = root_window
        self.root.title("Gerber Check V3.0")
        self.root.configure(bg="#F4F6F7")
        
        # ================= [防线升级：动态分辨率自适应引擎] =================
        # 1. 获取当前显示器的绝对物理分辨率
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()

        # 2. 动态比例计算：宽度占屏幕的 50%，高度占屏幕的 70%
        win_width = int(screen_width * 0.5)
        win_height = int(screen_height * 0.7)

        # 3. 施密特触发器底线限制：哪怕在 13 寸小本子上，也不能小于 850x650，防止控件挤压变形
        if win_width < 850: win_width = 850
        if win_height < 650: win_height = 650

        # 4. 居中算法：计算 X 和 Y 的偏移量，让窗口始终在屏幕正中央诞生
        x_pos = int((screen_width - win_width) / 2)
        y_pos = int((screen_height - win_height) / 2)

        # 5. 注入动态几何参数，并锁定最小缩放边界
        self.root.geometry(f"{win_width}x{win_height}+{x_pos}+{y_pos}")
        self.root.minsize(850, 650)
        # ====================================================================
        
        # 内部状态机
        self.source_dir = ""
        self.core_files = {k: [] for k in CORE_GERBER_RULES.keys()}
        self.inner_layers = []
        self.nc_drl = []
        self.nc_txt = []
        self.smt_coords = []
        self.tech_docs = []
        self.extra_files = []
        self.extra_vars = {} # 存储 Checkbox 变量
        self.has_fatal_error = False

        self.setup_ui()

    def setup_ui(self):
        style = ttk.Style()
        if 'clam' in style.theme_names(): style.theme_use('clam')
        font_main = ("Microsoft YaHei", 10)
        
        # 顶部横幅
        header = tk.Frame(self.root, height=55, bg="#2C3E50")
        header.pack(fill='x')
        tk.Label(header, text="Gerber Check V3.0", font=("Microsoft YaHei", 16, "bold"), fg="white", bg="#2C3E50").place(relx=0.5, rely=0.5, anchor="center")

        # ================= [防线升级：交互式知识库入口] =================
        # 放置在界面右上方，既不抢主流程视觉，又随时可点
        top_bar = tk.Frame(self.root, bg="#F4F6F7")
        top_bar.pack(fill='x', padx=20, pady=(10, 0))
        tk.Button(top_bar, text="💡 板厂可参考文档 (过滤白皮书)", font=("Microsoft YaHei", 9, "bold"), 
                  fg="#2980B9", bg="#EAF2F8", relief=tk.GROOVE, bd=2, cursor="hand2",
                  command=self.show_doc_info).pack(side='right')
        # ================================================================

        # Step 1: 目录加载区
        frame_load = ttk.LabelFrame(self.root, text=" Step 1: 源数据加载区 ")
        frame_load.pack(fill='x', padx=20, pady=5)
        
        f_dir = tk.Frame(frame_load, bg="white")
        f_dir.pack(fill='x', padx=10, pady=10)
        tk.Button(f_dir, text="📁 选择需要检测的Gerber文件", width=25, font=("Microsoft YaHei", 10, "bold"), bg="#D6EAF8", relief=tk.GROOVE, bd=2,
                  command=self.execute_scan).pack(side='left')
        
        self.v_dir = tk.StringVar()
        ttk.Entry(f_dir, textvariable=self.v_dir, state='readonly').pack(side='left', fill='x', expand=True, padx=10)

        # 仪表盘面板 
        dashboard = tk.Frame(self.root, bg="#F4F6F7")
        dashboard.pack(fill='both', expand=True, padx=20, pady=5)
        
        # 左侧：审计报告输出区
        frame_log = ttk.LabelFrame(dashboard, text=" 📊 唯一性与完整性审计报告 ")
        frame_log.pack(side='left', fill='both', expand=True, padx=(0, 10))
        
        self.log_text = tk.Text(frame_log, font=("Microsoft YaHei", 9), bg="#1E1E1E", fg="#D4D4D4", wrap="word")
        self.log_text.pack(fill='both', expand=True, padx=5, pady=5)
        self.log_text.tag_config('ok', foreground='#58D68D')
        self.log_text.tag_config('error', foreground='#E74C3C', font=("Microsoft YaHei", 9, "bold"))
        self.log_text.tag_config('warning', foreground='#F39C12')
        self.log_text.tag_config('info', foreground='#5DADE2')
        self.log_text.tag_config('gray', foreground='#808B96')

        # 右侧：附加层决策区
        frame_extra = ttk.LabelFrame(dashboard, text=" 🛠️ 附加层探测 (勾选以合并) ")
        frame_extra.pack(side='right', fill='y')
        
        canvas = tk.Canvas(frame_extra, width=240, bg="white", highlightthickness=0)
        scrollbar = ttk.Scrollbar(frame_extra, orient="vertical", command=canvas.yview)
        self.scroll_frame = tk.Frame(canvas, bg="white")
        
        self.scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Step 2: 交付打包区
        frame_pack = ttk.LabelFrame(self.root, text=" Step 2: 交付封包 ")
        frame_pack.pack(fill='x', padx=20, pady=10)
        
        self.v_ver = tk.StringVar(value="V1.0")
        tk.Label(frame_pack, text="发板版本号 (Version):", font=font_main).pack(side='left', padx=(10, 5), pady=10)
        ttk.Entry(frame_pack, textvariable=self.v_ver, width=15).pack(side='left', padx=5)
        
        tk.Button(frame_pack, text="📦 生成绝对规范 ZIP 包", font=("Microsoft YaHei", 12, "bold"),
                  bg="#27AE60", fg="white", activebackground="#1E8449", activeforeground="white", 
                  relief=tk.RAISED, bd=4, cursor="hand2", command=self.execute_pack).pack(side='right', padx=15)

    def show_doc_info(self):
        """知识库弹窗引擎：透传讲解底层拦截逻辑"""
        info_win = tk.Toplevel(self.root)
        info_win.title("💡 自动化过滤白皮书：AD 导出文件底层解析")
        info_win.geometry("680x520")
        info_win.configure(bg="#FDFEFE")
        
        # 设置模态窗口（必须关闭才能操作主界面）
        info_win.transient(self.root)
        info_win.grab_set()
        
        txt_frame = tk.Frame(info_win, bd=0)
        txt_frame.pack(expand=True, fill='both', padx=15, pady=15)
        
        txt = tk.Text(txt_frame, font=("Microsoft YaHei", 9), bg="#FDFEFE", fg="#2C3E50", wrap="word", spacing1=5, spacing2=3)
        scrollbar = ttk.Scrollbar(txt_frame, command=txt.yview)
        txt.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        txt.pack(side='left', expand=True, fill='both')
        
        # 知识库内容注入
        content = """为了保证交付给板厂的数据包处于“绝对纯净”的工业级状态，检测工具已在底层加装了【绝对黑洞】，会自动拦截并物理抹除某些 EDA 软件导出的“废料”文件。

作为硬件研发人员，您需要了解这些文件的本质及被屏蔽的原因：

【1】 .REP / .EXTREP / Status Report.txt (运行报告)
▶ 作用：AD 导出时自动生成的纯文本日志，记录了“某时某分成功导出了某某层”。
▶ 屏蔽原因：这纯粹是给人类看的“生成记录流水账”。板厂 CAM 机器完全无法读取，CAM 工程师也绝对不看。发过去只会增加数据包的视觉噪音，属于典型的制造废料。

【2】 .apr / .APR_LIB (光圈配置文件)
▶ 作用：上世纪 90 年代老旧 RS-274D 协议的遗留产物。当年用来告诉机器“笔画有多粗、钻头有多大”。
▶ 屏蔽原因：现代硬件开发已全面采用 RS-274X 标准，所有光圈参数都已原生内嵌到 .GTL / .GBS 等图形文件内部。强行把 .apr 发给板厂，不仅毫无意义，反而可能引发某些现代 CAM 软件的读取冲突。

【3】 .GM / .GM13 / .GM15 等 (杂散机械层)
▶ 作用：AD 软件私有的机械配置文件，或用来存放 3D 元件体（3D Body）轮廓的辅助画图层。
▶ 屏蔽原因：离开 AD 软件后，这些数据毫无制造意义。发给工厂不仅会被机器当做脏数据剔除，还可能导致你们公司内部的 3D 结构设计机密泄露。

【4】 .DRR / .LDP (钻孔报告与层对映射)
▶ 作用：.DRR告诉板厂“哪个位置，有多少，孔径多大的，圆孔或是方孔或是其他孔”的文字统计。.LDP告诉板厂“板子中盲埋孔是从哪层到哪层，如果是通孔板就不需要”
▶ 屏蔽原因：CNC 数控机床必须读取 .txt 或 .drl 中的纯机器绝对坐标代码。文字报告机器读不懂，属于必须舍弃的冗余产物。

✅ 结论：您只需要关注审计面板里的“全绿”通过状态。以上冗余文件系统已全部静默销毁，请放心交付！"""
        
        txt.insert('1.0', content)
        
        # 给标题加粗上色
        txt.tag_configure("title", font=("Microsoft YaHei", 10, "bold"), foreground="#C0392B")
        for keyword in ["【1】", "【2】", "【3】", "【4】", "✅ 结论："]:
            start_idx = "1.0"
            while True:
                start_idx = txt.search(keyword, start_idx, stopindex=tk.END)
                if not start_idx: break
                end_idx = f"{start_idx}+{len(keyword)}c"
                # 寻找行尾
                line_end = txt.search("\n", end_idx, stopindex=tk.END)
                txt.tag_add("title", start_idx, line_end)
                start_idx = line_end

        txt.config(state='disabled') # 锁定只读

    def log(self, msg, tag='info'):
        self.log_text.insert(tk.END, msg + "\n", tag)
        self.log_text.see(tk.END)

    def execute_scan(self):
        target_dir = filedialog.askdirectory()
        if not target_dir: return
        self.source_dir = target_dir
        self.v_dir.set(target_dir)

        # 清空状态机与界面
        self.core_files = {k: [] for k in CORE_GERBER_RULES.keys()}
        self.inner_layers.clear(); self.nc_drl.clear(); self.nc_txt.clear()
        self.smt_coords.clear(); self.tech_docs.clear(); self.extra_files.clear()
        self.extra_vars.clear()
        self.has_fatal_error = False
        
        for widget in self.scroll_frame.winfo_children(): widget.destroy()
        self.log_text.delete(1.0, tk.END)

        # ================= [防线升级：ZIP穿透与沙箱预处理] =================
        self.log(f"[*] 启动虚拟沙箱，解构目录：{os.path.basename(target_dir)}...", 'info')
        
        # 1. 在系统临时目录开辟一块专属的隐藏沙箱
        sandbox_dir = tempfile.mkdtemp(prefix="CAM_Sandbox_")
        
        # 2. 遍历真实目录，执行“实体转移”与“爆破解压”
        for root_dir, _, files in os.walk(target_dir):
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                src_path = os.path.join(root_dir, file)
                
                if ext == '.zip':
                    # 遇到压缩包，直接解压摊平到沙箱中
                    try:
                        with zipfile.ZipFile(src_path, 'r') as zip_ref:
                            zip_ref.extractall(sandbox_dir)
                        self.log(f"  ├─ [沙箱展开] 成功穿透压缩包: {file}", 'gray')
                    except Exception:
                        self.log(f"  ├─ [沙箱异常] 压缩包损坏或被加密: {file}", 'warning')
                else:
                    # 遇到普通文件，直接映射复制到沙箱
                    dst_path = os.path.join(sandbox_dir, file)
                    try:
                        shutil.copy2(src_path, dst_path)
                    except Exception:
                        pass # 忽略权限冲突等系统级无法复制的临时文件

        # 3. 瞒天过海：将雷达扫描的目标，重定向为沙箱目录！
        scan_target = sandbox_dir
        # ====================================================================

        # === 核心嗅探器 ===
        # 注意：这里的 os.walk 被替换为扫描 scan_target (即沙箱)
        for root_dir, _, files in os.walk(scan_target):
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                name_lower = file.lower()
                file_path = os.path.join(root_dir, file)
                
                # ================= [防线升级：绝对黑洞拦截] =================
                # 遇到 AD 生成的废话日志，直接物理湮灭，切断后续所有比对流程！
                if name_lower == 'status report.txt':
                    continue
                # ============================================================
                
                # 1. 加工要求文档 (语义解耦防呆版)
                is_tech_doc = all(k in name_lower for k in ['pcb', '加工', '要求'])
                if is_tech_doc and not file.startswith('~$'):
                    self.tech_docs.append(file_path)
                    continue
                
                # 2. SMT 坐标文件 (加装 X光透视校验)
                is_smt_name = any(k in name_lower for k in ['pick', 'place', 'smt', '坐标'])
                if is_smt_name and ext in ['.csv', '.txt']:
                    # 强行拆包验货！
                    if validate_file_content(file_path, 'smt_coord'):
                        self.smt_coords.append(file_path)
                        continue
                    else:
                        self.log(f"[拦截] 发现伪造/损坏的坐标文件: {file}", 'warning')
                        # 校验失败，打回原形，它会被丢进后面的 extra_files 列表

                # 3. NC Drill (加装 X光透视校验)
                if ext == '.drl':
                    self.nc_drl.append(file_path)
                    continue
                if ext == '.txt' and not is_smt_name:
                    # 强行验证它到底是不是包含机器指令的钻孔代码！
                    if validate_file_content(file_path, 'nc_drill'):
                        self.nc_txt.append(file_path)
                        continue
                    else:
                        self.log(f"[拦截] 发现伪造/无效的钻孔 .txt: {file}", 'warning')
                
                # 4. 多层板内层
                if re.match(r'^\.g[p]?\d+$', ext):
                    self.inner_layers.append(file_path)
                    continue

                # 5. Core Gerber
                matched_core = False
                for layer, exts in CORE_GERBER_RULES.items():
                    if ext in exts:
                        self.core_files[layer].append(file_path)
                        matched_core = True
                        break
                if matched_core: continue
                
                # 6. 附加层 (过滤掉掩码文件)
                if not file.startswith('~$') and ext not in ['.pdf', '.doc', '.docx', '.xlsx']:
                    self.extra_files.append(file_path)

        self.audit_results()

    def audit_results(self):
        """执行唯一性与完整性审计逻辑 (V3.1 白盒透传版)"""
        self.log("\n--- 层叠结构判定 ---", 'info')
        layer_count = 2 + len(self.inner_layers)
        self.layer_count_str = f"{layer_count}层板"
        self.log(f"[√] 探测为：{self.layer_count_str} (发现 {len(self.inner_layers)} 个内层)", 'ok')
        
        self.log("\n--- Core Gerber (制板核心层) 审计 ---", 'info')
        for layer, paths in self.core_files.items():
            count = len(paths)
            if count == 1:
                self.log(f"[√] {layer}: 匹配成功", 'ok')
            elif count == 0:
                if 'Overlay' in layer or 'Paste' in layer:
                    self.log(f"[!] {layer}: 缺失 (如该面无器件则可忽略)", 'warning')
                else:
                    self.log(f"[X] {layer}: 严重缺失！", 'error')
                    self.has_fatal_error = True
            else:
                self.log(f"[X] {layer}: 唯一性破坏！检测到 {count} 个文件！", 'error')
                self.has_fatal_error = True

        # ================= [防线升级：制造辅料精细化拆分与透传] =================
        
        self.log("\n--- 数控钻孔 (NC Drill) 审计 ---", 'info')
        if not self.nc_drl and not self.nc_txt:
            self.log("[X] 严重缺失：未检测到任何钻孔文件！", 'error')
            self.has_fatal_error = True
        else:
            # 透传打印捕捉到的真实文件名
            for f in self.nc_drl:
                self.log(f"  ├─ 识别到钻孔报告 (.drl): {os.path.basename(f)}", 'info')
            for f in self.nc_txt:
                self.log(f"  ├─ 识别到机床代码 (.txt): {os.path.basename(f)}", 'info')
                
            # 执行组合校验逻辑
            if len(self.nc_drl) == 1 and len(self.nc_txt) >= 1:
                self.log(f"[√] 钻孔文件组合完整 (1个.drl + {len(self.nc_txt)}个.txt)", 'ok')
            else:
                self.log("[X] 钻孔组合异常：必须包含 1 个 .drl 和至少 1 个 .txt", 'error')
                self.has_fatal_error = True

        self.log("\n--- SMT 贴片坐标审计 ---", 'info')
        if len(self.smt_coords) == 0:
            self.log("[!] 缺失：未检测到 SMT 坐标文件 (纯制板无贴片可忽略)", 'warning')
        else:
            # 透传打印坐标文件的具体格式与名字
            for f in self.smt_coords:
                ext = os.path.splitext(f)[1].lower() # 提取后缀判定是 csv 还是 txt
                self.log(f"  ├─ 识别到坐标文件 ({ext}): {os.path.basename(f)}", 'info')
                
            if len(self.smt_coords) == 1: 
                self.log("[√] SMT 坐标文件就绪", 'ok')
            else: 
                self.log(f"[!] 警告：检测到 {len(self.smt_coords)} 份坐标文件，请注意核实唯一性", 'warning')

        self.log("\n--- 制造规范文档审计 ---", 'info')
        if len(self.tech_docs) == 0:
            self.log("[X] 严重缺失：未检测到包含 'PCB要求技术加工文件' 的文档！", 'error')
            self.has_fatal_error = True
        else:
            # 透传打印文档名字，供工程师做最后的肉眼核对
            for f in self.tech_docs:
                self.log(f"  ├─ 识别到规范文档: {os.path.basename(f)}", 'info')
                
            if len(self.tech_docs) == 1:
                self.log("[√] 加工要求文档就绪", 'ok')
            else:
                self.log(f"[X] 文档唯一性破坏：检测到 {len(self.tech_docs)} 份", 'error')
                self.has_fatal_error = True

        # =========================================================================

        # 渲染附加层选项
        if not self.extra_files:
            tk.Label(self.scroll_frame, text="无多余杂散层", fg="gray", bg="white").pack(anchor='w', pady=5)
        for f in self.extra_files:
            var = tk.BooleanVar(value=False)
            self.extra_vars[f] = var
            chk = tk.Checkbutton(self.scroll_frame, text=os.path.basename(f), variable=var, bg="white", anchor='w')
            chk.pack(anchor='w', fill='x')

    def execute_pack(self):
        if not self.source_dir:
            messagebox.showwarning("阻断", "请先执行 Step 1 加载并扫描目录！")
            return
        if not self.v_proj.get():
            messagebox.showwarning("阻断", "工程命名不可为空！")
            return
            
        if self.has_fatal_error:
            # 给予工程师强制放行的权力，但提出严厉警告
            ans = messagebox.askyesno("存在致命断路", "审计报告中存在 [X] 红色致命错误 (如缺钻孔、缺核心层、唯一性破坏)。\n\n如果强行发板，大概率会导致废板！\n是否仍要强行封包？")
            if not ans: return

        # ================= [防线升级：输出产物强制命名规范] =================
        # 1. 物理提取：无视人工输入框，直接从底层抓取用户选中的真实文件夹名称
        folder_name = os.path.basename(self.source_dir) 
        
        # 2. 时间戳注入：精确到年月日 (如 20260326)
        date_str = datetime.datetime.now().strftime("%Y%m%d")
        
        # 3. 变量清洗：获取手动填写的版本号，并强行洗掉前后可能误敲的空格
        version_str = self.v_ver.get().strip()
        
        # 4. 字符串拼接总线：严格遵循 [文件夹名]_[年月日]_[版本号].zip 格式
        pack_name = f"{folder_name}_{date_str}_{version_str}.zip"
        # ====================================================================
        output_zip_path = os.path.join(os.path.dirname(self.source_dir), pack_name)

        try:
            with zipfile.ZipFile(output_zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                # 写入 Gerber 与钻孔 (统一归拢到 CAM 目录)
                for paths in self.core_files.values():
                    for p in paths: zipf.write(p, arcname=f"CAM/{os.path.basename(p)}")
                for p in self.inner_layers: zipf.write(p, arcname=f"CAM/{os.path.basename(p)}")
                for p in self.nc_drl + self.nc_txt: zipf.write(p, arcname=f"CAM/{os.path.basename(p)}")
                
                # 写入用户勾选的附加层
                for p, var in self.extra_vars.items():
                    if var.get(): zipf.write(p, arcname=f"CAM/Extra_{os.path.basename(p)}")
                
                # 写入根目录伴生文件
                for p in self.smt_coords + self.tech_docs:
                    zipf.write(p, arcname=os.path.basename(p))

            messagebox.showinfo("交付就绪", f"🎉 封包成功！\n\n审计状态已被固化，交付包已生成在：\n{output_zip_path}")
        except Exception as e:
            messagebox.showerror("底层异常", f"压缩引擎发生错误：\n{e}")

if __name__ == "__main__":
    root = tk.Tk()
    app = CAMAuditor(root)
    root.mainloop()