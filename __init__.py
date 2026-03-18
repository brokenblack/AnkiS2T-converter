"""
Anki 中文工具箱
- 簡體 → 繁體轉換（OpenCC）
- 英文 → 繁體翻譯（Groq / Gemini）
版本：3.0.0
"""

import re
import json
import sys
import subprocess
import urllib.request
import urllib.error
import urllib.parse
from aqt import mw
from aqt.utils import showInfo, showWarning, qconnect, askUser
from aqt.qt import (
    QAction, QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QCheckBox,
    QListWidget, QListWidgetItem, QProgressBar,
    QGroupBox, QTextEdit, QLineEdit, QTabWidget,
    QWidget, Qt
)

# ════════════════════════════════════════════════════════════════
#  OpenCC（自動安裝到 Anki 的 Python 環境）
# ════════════════════════════════════════════════════════════════

def _ensure_opencc():
    try:
        from opencc import OpenCC
        return True
    except ImportError:
        pass
    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "opencc-python-reimplemented"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        from opencc import OpenCC
        return True
    except Exception:
        return False

OPENCC_AVAILABLE = _ensure_opencc()

try:
    from opencc import OpenCC
except ImportError:
    pass


# ════════════════════════════════════════════════════════════════
#  工具函式
# ════════════════════════════════════════════════════════════════

def get_converter(mode: str):
    if not OPENCC_AVAILABLE:
        return None
    return OpenCC(mode)


def convert_html_safe(cc, text: str) -> str:
    """只轉換 HTML 標籤外的純文字"""
    parts = re.split(r'(<[^>]+>)', text)
    return ''.join(
        part if part.startswith('<') else cc.convert(part)
        for part in parts
    )


def strip_html(text: str) -> str:
    return re.sub(r'<[^>]+>', '', text).strip()


def is_mostly_english(text: str) -> bool:
    plain = strip_html(text)
    if not plain:
        return False
    english_chars = sum(1 for c in plain if ord(c) < 128)
    return english_chars / max(len(plain), 1) > 0.7


def is_token_exhausted(err: str) -> bool:
    """判斷錯誤是否為 token 免費用量耗盡"""
    keywords = [
        "rate limit", "quota", "exceeded", "tokens per",
        "limit exceeded", "too many requests", "429",
        "resource exhausted", "insufficient_quota",
    ]
    return any(k in err.lower() for k in keywords)


# ════════════════════════════════════════════════════════════════
#  Groq API
# ════════════════════════════════════════════════════════════════

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS  = [
    "llama-3.3-70b-versatile",
    "llama-3.1-70b-versatile",
    "llama-3.1-8b-instant",
    "mixtral-8x7b-32768",
    "gemma2-9b-it",
]
GROQ_DEFAULT = GROQ_MODELS[0]


def groq_translate(api_key: str, english_text: str, model: str = None):
    if not model:
        model = GROQ_DEFAULT
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是專業翻譯，請將使用者提供的英文翻譯成繁體中文（台灣慣用語）。"
                    "只輸出翻譯結果，不加任何說明、引號或前綴。"
                )
            },
            {"role": "user", "content": english_text}
        ],
        "temperature": 0.2,
        "max_tokens": 512,
    }
    req = urllib.request.Request(
        GROQ_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip(), None
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        return None, f"HTTP {e.code}: {body[:300]}"
    except Exception as e:
        return None, str(e)


# ════════════════════════════════════════════════════════════════
#  Gemini API
# ════════════════════════════════════════════════════════════════

GEMINI_MODELS  = [
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-1.5-flash",
    "gemini-1.5-pro",
]
GEMINI_DEFAULT = GEMINI_MODELS[0]


def gemini_translate(api_key: str, english_text: str, model: str = None):
    if not model:
        model = GEMINI_DEFAULT
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{
            "parts": [{
                "text": (
                    "你是專業翻譯，請將以下英文翻譯成繁體中文（台灣慣用語）。"
                    "只輸出翻譯結果，不加任何說明、引號或前綴。\n\n"
                    + english_text
                )
            }]
        }]
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["candidates"][0]["content"]["parts"][0]["text"].strip(), None
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        return None, f"HTTP {e.code}: {body[:300]}"
    except Exception as e:
        return None, str(e)


# ════════════════════════════════════════════════════════════════
#  簡繁轉換邏輯
# ════════════════════════════════════════════════════════════════

def already_has_translation(html: str) -> bool:
    return bool(re.search(r'<br\s*/?>.*[\u4e00-\u9fff]', html, re.IGNORECASE | re.DOTALL))


def append_translation(original_html: str, translation: str) -> str:
    return f"{original_html}<br><br>{translation}"


def convert_notes(notetype_name, field_names, mode, dry_run=False):
    cc = get_converter(mode)
    if cc is None:
        return None, "OpenCC 未安裝，請執行：pip install opencc-python-reimplemented"

    query = f'note:"{notetype_name}"' if notetype_name != "（全部筆記類型）" else ""
    note_ids = mw.col.find_notes(query)
    if not note_ids:
        return [], "找不到任何筆記"

    results = []
    for note_id in note_ids:
        note = mw.col.get_note(note_id)
        changes = []
        for fname in note.keys():
            if field_names and fname not in field_names:
                continue
            original = note[fname]
            if not original.strip():
                continue
            converted = convert_html_safe(cc, original)
            if converted != original:
                changes.append({"field": fname, "before": original, "after": converted})
                if not dry_run:
                    note[fname] = converted
        if changes:
            results.append({"note_id": note_id, "changes": changes})
            if not dry_run:
                mw.col.update_note(note)

    if not dry_run:
        mw.col.save()
    return results, None


# ════════════════════════════════════════════════════════════════
#  英文翻譯邏輯
# ════════════════════════════════════════════════════════════════

def translate_notes(notetype_name, field_names, api_key, dry_run=False,
                    provider="groq", model=None):
    query = f'note:"{notetype_name}"' if notetype_name != "（全部筆記類型）" else ""
    note_ids = mw.col.find_notes(query)
    if not note_ids:
        return [], "找不到任何筆記"

    results = []
    errors  = []

    for note_id in note_ids:
        note = mw.col.get_note(note_id)
        changes = []

        for fname in note.keys():
            if field_names and fname not in field_names:
                continue
            original = note[fname]
            if not original.strip():
                continue
            if not is_mostly_english(original):
                continue
            if already_has_translation(original):
                continue

            plain_en = strip_html(original)

            if provider == "gemini":
                translation, err = gemini_translate(api_key, plain_en, model)
            else:
                translation, err = groq_translate(api_key, plain_en, model)

            if err:
                # 判斷是否為 token 用量耗盡，顯示友善訊息
                if is_token_exhausted(err):
                    errors.append(f"[{fname}] {plain_en[:40]}... → token 免費用量耗盡")
                else:
                    errors.append(f"[{fname}] {plain_en[:40]}... → {err}")
                continue

            new_content = append_translation(original, translation)
            changes.append({
                "field":       fname,
                "before":      original,
                "after":       new_content,
                "translation": translation,
            })
            if not dry_run:
                note[fname] = new_content

        if changes:
            results.append({"note_id": note_id, "changes": changes})
            if not dry_run:
                mw.col.update_note(note)

    if not dry_run:
        mw.col.save()

    return results, ("\n".join(errors) if errors else None)


# ════════════════════════════════════════════════════════════════
#  預覽 Dialog
# ════════════════════════════════════════════════════════════════

class PreviewDialog(QDialog):
    def __init__(self, results, title="預覽", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(640, 420)
        self.confirmed = False

        layout = QVBoxLayout()
        layout.addWidget(QLabel(f"共 <b>{len(results)}</b> 張卡片將被修改："))

        preview = QTextEdit()
        preview.setReadOnly(True)
        lines = []
        for i, r in enumerate(results[:20]):
            lines.append(f"══ 筆記 #{i+1} ══")
            for c in r["changes"]:
                lines.append(f"  [{c['field']}]")
                lines.append(f"  前：{strip_html(c['before'])[:80]}")
                lines.append(f"  後：{strip_html(c['after'])[:80]}")
                lines.append("")
        if len(results) > 20:
            lines.append(f"… 還有 {len(results)-20} 張（略）")
        preview.setPlainText("\n".join(lines))
        layout.addWidget(preview)

        btns = QHBoxLayout()
        btn_ok = QPushButton("✅ 確認執行")
        btn_cancel = QPushButton("❌ 取消")
        qconnect(btn_ok.clicked, lambda: (setattr(self, 'confirmed', True), self.accept()))
        qconnect(btn_cancel.clicked, self.reject)
        btns.addWidget(btn_ok)
        btns.addWidget(btn_cancel)
        layout.addLayout(btns)
        self.setLayout(layout)


# ════════════════════════════════════════════════════════════════
#  主 Dialog
# ════════════════════════════════════════════════════════════════

class MainDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Anki 中文工具箱")
        self.setMinimumWidth(500)
        layout = QVBoxLayout()
        tabs = QTabWidget()
        tabs.addTab(self._build_s2t_tab(),      "🔄  簡繁轉換")
        tabs.addTab(self._build_translate_tab(), "🌐  英文翻譯")
        layout.addWidget(tabs)
        self.setLayout(layout)

    # ── 共用 helper ──────────────────────────────────────────────
    def _make_notetype_combo(self):
        combo = QComboBox()
        combo.addItem("（全部筆記類型）")
        for nt in sorted(mw.col.models.all(), key=lambda m: m['name']):
            combo.addItem(nt['name'])
        return combo

    def _make_field_list(self):
        lst = QListWidget()
        lst.setMaximumHeight(130)
        return lst

    def _refresh_fields(self, notetype_name, field_list):
        field_list.clear()
        if notetype_name == "（全部筆記類型）":
            return
        model = mw.col.models.by_name(notetype_name)
        if not model:
            return
        for fld in model['flds']:
            item = QListWidgetItem(fld['name'])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            field_list.addItem(item)

    def _get_checked_fields(self, field_list):
        return [
            field_list.item(i).text()
            for i in range(field_list.count())
            if field_list.item(i).checkState() == Qt.CheckState.Checked
        ]

    # ════════════════════════════════════════════════════════════
    #  Tab 1：簡繁轉換
    # ════════════════════════════════════════════════════════════
    def _build_s2t_tab(self):
        w = QWidget()
        layout = QVBoxLayout()

        if not OPENCC_AVAILABLE:
            warn = QLabel("⚠️ 找不到 OpenCC！\n請執行：pip install opencc-python-reimplemented")
            warn.setStyleSheet("color:red; font-weight:bold;")
            layout.addWidget(warn)

        g1 = QGroupBox("筆記類型")
        g1l = QVBoxLayout()
        self.s2t_notetype = self._make_notetype_combo()
        qconnect(self.s2t_notetype.currentTextChanged,
                 lambda t: self._refresh_fields(t, self.s2t_fields))
        g1l.addWidget(self.s2t_notetype)
        g1.setLayout(g1l)
        layout.addWidget(g1)

        g2 = QGroupBox("欄位（不勾選 = 全部）")
        g2l = QVBoxLayout()
        self.s2t_fields = self._make_field_list()
        g2l.addWidget(self.s2t_fields)
        g2.setLayout(g2l)
        layout.addWidget(g2)

        g3 = QGroupBox("轉換模式")
        g3l = QVBoxLayout()
        self.s2t_mode = QComboBox()
        self.s2t_mode.addItems([
            "s2twp  （繁體台灣＋詞彙，推薦）",
            "s2tw   （繁體台灣）",
            "s2hk   （繁體香港）",
            "s2t    （繁體通用）",
        ])
        g3l.addWidget(self.s2t_mode)
        g3.setLayout(g3l)
        layout.addWidget(g3)

        self.s2t_preview = QCheckBox("執行前先預覽")
        self.s2t_preview.setChecked(True)
        layout.addWidget(self.s2t_preview)

        self.s2t_progress = QProgressBar()
        self.s2t_progress.setVisible(False)
        layout.addWidget(self.s2t_progress)

        btn = QPushButton("🔄 開始轉換")
        btn.setEnabled(OPENCC_AVAILABLE)
        qconnect(btn.clicked, self._run_s2t)
        layout.addWidget(btn)

        w.setLayout(layout)
        return w

    def _run_s2t(self):
        notetype = self.s2t_notetype.currentText()
        fields   = self._get_checked_fields(self.s2t_fields)
        mode     = self.s2t_mode.currentText().split()[0]

        if not askUser("⚠️ 轉換不可逆，請確認已備份資料庫。\n\n繼續？"):
            return

        if self.s2t_preview.isChecked():
            self.s2t_progress.setVisible(True)
            self.s2t_progress.setRange(0, 0)
            results, err = convert_notes(notetype, fields, mode, dry_run=True)
            self.s2t_progress.setVisible(False)
            if err:
                return showWarning(err)
            if not results:
                return showInfo("沒有找到需要轉換的內容。")
            dlg = PreviewDialog(results, "簡繁轉換預覽", self)
            dlg.exec()
            if not dlg.confirmed:
                return

        self.s2t_progress.setVisible(True)
        self.s2t_progress.setRange(0, 0)
        results, err = convert_notes(notetype, fields, mode, dry_run=False)
        self.s2t_progress.setVisible(False)
        showWarning(err) if err else showInfo(f"✅ 完成！共修改 {len(results)} 張卡片。")

    # ════════════════════════════════════════════════════════════
    #  Tab 2：英文翻譯
    # ════════════════════════════════════════════════════════════
    def _build_translate_tab(self):
        w = QWidget()
        layout = QVBoxLayout()
        cfg = mw.addonManager.getConfig(__name__) or {}

        # 服務商選擇
        gp = QGroupBox("翻譯服務")
        gpl = QVBoxLayout()
        self.tr_provider = QComboBox()
        self.tr_provider.addItems(["Groq", "Gemini"])
        qconnect(self.tr_provider.currentTextChanged, self._on_provider_changed)
        gpl.addWidget(self.tr_provider)
        gp.setLayout(gpl)
        layout.addWidget(gp)

        # ── Groq 設定 ────────────────────────────────────────────
        self.groq_group = QGroupBox("Groq 設定")
        groq_l = QVBoxLayout()
        groq_l.addWidget(QLabel("API Key："))
        kr = QHBoxLayout()
        self.groq_key_input = QLineEdit()
        self.groq_key_input.setPlaceholderText("gsk_xxxxxxxxxxxxxxxxxxxx")
        self.groq_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.groq_key_input.setText(cfg.get("groq_api_key", ""))
        kr.addWidget(self.groq_key_input)
        gbtn = QPushButton("💾")
        gbtn.setFixedWidth(36)
        qconnect(gbtn.clicked, self._save_groq_key)
        kr.addWidget(gbtn)
        groq_l.addLayout(kr)
        groq_l.addWidget(QLabel("模型："))
        self.groq_model_combo = QComboBox()
        self.groq_model_combo.setEditable(True)
        self.groq_model_combo.addItems(GROQ_MODELS)
        saved_model = cfg.get("groq_model", GROQ_DEFAULT)
        idx = self.groq_model_combo.findText(saved_model)
        if idx >= 0:
            self.groq_model_combo.setCurrentIndex(idx)
        else:
            self.groq_model_combo.setCurrentText(saved_model)
        groq_l.addWidget(self.groq_model_combo)
        msave = QPushButton("💾 儲存模型")
        qconnect(msave.clicked, self._save_groq_model)
        groq_l.addWidget(msave)
        mhint = QLabel("可下拉選擇，或直接輸入 Groq 支援的模型名稱。")
        mhint.setStyleSheet("color:gray; font-size:11px;")
        groq_l.addWidget(mhint)
        self.groq_group.setLayout(groq_l)
        layout.addWidget(self.groq_group)

        # ── Gemini 設定 ──────────────────────────────────────────
        self.gemini_group = QGroupBox("Gemini 設定")
        gemini_l = QVBoxLayout()
        gemini_l.addWidget(QLabel("API Key："))
        gkr = QHBoxLayout()
        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setPlaceholderText("AIzaSy...")
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key_input.setText(cfg.get("gemini_api_key", ""))
        gkr.addWidget(self.gemini_key_input)
        gkbtn = QPushButton("💾")
        gkbtn.setFixedWidth(36)
        qconnect(gkbtn.clicked, self._save_gemini_key)
        gkr.addWidget(gkbtn)
        gemini_l.addLayout(gkr)
        gemini_l.addWidget(QLabel("模型："))
        self.gemini_model_combo = QComboBox()
        self.gemini_model_combo.setEditable(True)
        self.gemini_model_combo.addItems(GEMINI_MODELS)
        saved_gmodel = cfg.get("gemini_model", GEMINI_DEFAULT)
        gidx = self.gemini_model_combo.findText(saved_gmodel)
        if gidx >= 0:
            self.gemini_model_combo.setCurrentIndex(gidx)
        else:
            self.gemini_model_combo.setCurrentText(saved_gmodel)
        gemini_l.addWidget(self.gemini_model_combo)
        gmsave = QPushButton("💾 儲存模型")
        qconnect(gmsave.clicked, self._save_gemini_model)
        gemini_l.addWidget(gmsave)
        model_link = QLabel('請去 <a href="https://ai.google.dev/gemini-api/docs/models?hl=zh-tw">這裡</a> 確認可用模型。')
        model_link.setOpenExternalLinks(True)
        model_link.setStyleSheet("color:gray; font-size:11px;")
        gemini_l.addWidget(model_link)
        ghint = QLabel("在 aistudio.google.com 申請，免費額度相當大，無需綁定信用卡。")
        ghint.setStyleSheet("color:gray; font-size:11px;")
        gemini_l.addWidget(ghint)
        self.gemini_group.setLayout(gemini_l)
        self.gemini_group.setVisible(False)
        layout.addWidget(self.gemini_group)

        # ── 筆記類型 ─────────────────────────────────────────────
        g1 = QGroupBox("筆記類型")
        g1l = QVBoxLayout()
        self.tr_notetype = self._make_notetype_combo()
        qconnect(self.tr_notetype.currentTextChanged,
                 lambda t: self._refresh_fields(t, self.tr_fields))
        g1l.addWidget(self.tr_notetype)
        g1.setLayout(g1l)
        layout.addWidget(g1)

        # ── 欄位 ─────────────────────────────────────────────────
        g2 = QGroupBox("要翻譯的欄位（不勾選 = 全部）")
        g2l = QVBoxLayout()
        self.tr_fields = self._make_field_list()
        g2l.addWidget(self.tr_fields)
        fnote = QLabel("非英文欄位 / 已有翻譯的欄位會自動略過。")
        fnote.setStyleSheet("color:gray; font-size:11px;")
        g2l.addWidget(fnote)
        g2.setLayout(g2l)
        layout.addWidget(g2)

        self.tr_preview = QCheckBox("執行前先預覽")
        self.tr_preview.setChecked(True)
        layout.addWidget(self.tr_preview)

        self.tr_progress = QProgressBar()
        self.tr_progress.setVisible(False)
        layout.addWidget(self.tr_progress)

        btn = QPushButton("🌐 開始翻譯")
        qconnect(btn.clicked, self._run_translate)
        layout.addWidget(btn)

        w.setLayout(layout)
        return w

    def _on_provider_changed(self, provider: str):
        self.groq_group.setVisible(provider == "Groq")
        self.gemini_group.setVisible(provider == "Gemini")

    def _save_groq_key(self):
        cfg = mw.addonManager.getConfig(__name__) or {}
        cfg["groq_api_key"] = self.groq_key_input.text().strip()
        mw.addonManager.writeConfig(__name__, cfg)
        showInfo("Groq API Key 已儲存。")

    def _save_groq_model(self):
        cfg = mw.addonManager.getConfig(__name__) or {}
        cfg["groq_model"] = self.groq_model_combo.currentText().strip()
        mw.addonManager.writeConfig(__name__, cfg)
        showInfo(f"模型已儲存：{cfg['groq_model']}")

    def _save_gemini_key(self):
        cfg = mw.addonManager.getConfig(__name__) or {}
        cfg["gemini_api_key"] = self.gemini_key_input.text().strip()
        mw.addonManager.writeConfig(__name__, cfg)
        showInfo("Gemini API Key 已儲存。")

    def _save_gemini_model(self):
        cfg = mw.addonManager.getConfig(__name__) or {}
        cfg["gemini_model"] = self.gemini_model_combo.currentText().strip()
        mw.addonManager.writeConfig(__name__, cfg)
        showInfo(f"模型已儲存：{cfg['gemini_model']}")

    def _run_translate(self):
        provider = self.tr_provider.currentText()
        if provider == "Groq":
            api_key      = self.groq_key_input.text().strip()
            model        = self.groq_model_combo.currentText().strip()
            provider_key = "groq"
            if not api_key:
                return showWarning("請先輸入 Groq API Key。")
        else:
            api_key      = self.gemini_key_input.text().strip()
            model        = self.gemini_model_combo.currentText().strip()
            provider_key = "gemini"
            if not api_key:
                return showWarning("請先輸入 Gemini API Key。")

        notetype = self.tr_notetype.currentText()
        fields   = self._get_checked_fields(self.tr_fields)

        if not askUser("翻譯結果會直接附加在欄位內，不可逆。\n請確認已備份資料庫。\n\n繼續？"):
            return

        kwargs = dict(provider=provider_key, model=model)

        if self.tr_preview.isChecked():
            self.tr_progress.setVisible(True)
            self.tr_progress.setRange(0, 0)
            results, err = translate_notes(notetype, fields, api_key, dry_run=True, **kwargs)
            self.tr_progress.setVisible(False)
            if not results:
                msg = "沒有找到符合條件的英文欄位。"
                if err:
                    msg += f"\n\n錯誤：\n{err}"
                return showInfo(msg)
            dlg = PreviewDialog(results, "翻譯預覽", self)
            dlg.exec()
            if not dlg.confirmed:
                return

        self.tr_progress.setVisible(True)
        self.tr_progress.setRange(0, 0)
        results, err = translate_notes(notetype, fields, api_key, dry_run=False, **kwargs)
        self.tr_progress.setVisible(False)

        msg = f"完成！共翻譯 {len(results)} 張卡片。"
        if err:
            msg += f"\n\n部分失敗：\n{err}"
        showInfo(msg)


# ════════════════════════════════════════════════════════════════
#  入口
# ════════════════════════════════════════════════════════════════

def open_main():
    MainDialog(mw).exec()

action = QAction("中文工具箱（簡繁轉換 ／ 英文翻譯）", mw)
qconnect(action.triggered, open_main)
mw.form.menuTools.addAction(action)
