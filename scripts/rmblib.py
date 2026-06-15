# -*- coding: utf-8 -*-
"""报销单生成共享库:中文大写金额解析、发票字段解析、Chrome 渲染。"""
import os, re, subprocess, json

# ---------- 中文大写金额 → 数字 ----------
# 多模板发票下唯一可靠的金额来源(不能用 max(¥),发票有负数折扣行)。
_DIG = {'零':0,'壹':1,'贰':2,'叁':3,'肆':4,'伍':5,'陆':6,'柒':7,'捌':8,'玖':9}
_UNIT = {'拾':10,'佰':100,'仟':1000,'万':10000,'亿':100000000}

def cn_capital_to_num(s):
    """'壹仟叁佰贰拾柒圆伍角整' -> 1327.50。解析失败返回 None。"""
    m = re.search(r"([零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+)[圆元]([零壹贰叁肆伍陆柒捌玖角分整]*)", s)
    if not m:
        return None
    ip, fp = m.group(1), m.group(2)
    total = section = num = 0
    for c in ip:
        if c in _DIG:
            num = _DIG[c]
        elif c in _UNIT:
            u = _UNIT[c]
            if u >= 10000:
                section = (section + num) * u; total += section; section = 0
            else:
                section += num * u
            num = 0
    total += section + num
    jiao = fen = 0
    mj = re.search(r"([零壹贰叁肆伍陆柒捌玖])角", fp)
    mf = re.search(r"([零壹贰叁肆伍陆柒捌玖])分", fp)
    if mj: jiao = _DIG[mj.group(1)]
    if mf: fen = _DIG[mf.group(1)]
    return round(total + jiao/10 + fen/100, 2)

# ---------- 数字 → 中文大写(用于报销单展示) ----------
def num_to_cn_capital(n):
    DIG="零壹贰叁肆伍陆柒捌玖"; UNIT=["","拾","佰","仟"]; BIG=["","万","亿"]
    n=round(n,2); yuan=int(n); jiao=int(round((n-yuan)*100))
    if yuan==0:
        s="零"
    else:
        grp=[]; y=yuan
        while y>0: grp.append(y%10000); y//=10000
        parts=[]
        for gi in range(len(grp)-1,-1,-1):
            g=grp[gi]
            if g==0:
                if parts and not parts[-1].endswith("零"): parts.append("零")
                continue
            gs=""; zero=False
            for pos in range(3,-1,-1):
                d=(g//(10**pos))%10
                if d==0:
                    zero=True
                else:
                    if zero and gs: gs+="零"
                    zero=False; gs+=DIG[d]+UNIT[pos]
            parts.append(gs+BIG[gi])
        s="".join(parts)
    s+="圆"
    if jiao==0:
        s+="整"
    else:
        j=jiao//10; f=jiao%10
        if j: s+=DIG[j]+"角"
        if f: s+=DIG[f]+"分"
        elif j: s+="整"
    return s

# ---------- 费用类别推断 ----------
def infer_category(project_or_text):
    t = project_or_text or ""
    if "餐饮" in t: return "餐饮费"
    if "运输" in t or "客运" in t or "出行" in t: return "交通费"
    if "信息技术" in t or "云" in t: return "云服务费"
    if "技术服务" in t or "技术开发" in t: return "技术服务费"
    if "住宿" in t or "酒店" in t: return "住宿费"
    if "办公" in t or "物业" in t or "场地" in t: return "办公服务费"
    return "其他"

# ---------- 增值税电子发票字段解析(PDF 文本) ----------
def parse_invoice_text(text, buyer_hint=None):
    """从 pymupdf 提取的发票文本解析结构化字段。返回 dict。"""
    t = text
    inv = re.search(r"\b(\d{20})\b", t)
    date = re.search(r"(\d{4})年(\d{2})月(\d{2})日", t)
    names = re.findall(r"名称[:：]\s*([^\n]+)", t)
    taxids = re.findall(r"\b([0-9A-Z]{18})\b", t)
    # 大写金额(权威)
    cap = re.search(r"([零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+[圆元][零壹贰叁肆伍陆柒捌玖角分整]*)", t)
    total = cn_capital_to_num(cap.group(1)) if cap else None
    rate = re.search(r"\b(\d{1,2})%", t)
    proj = re.search(r"(\*[^*\n]+\*[^\n0-9]+)", t)
    # 买方/卖方:买方通常含 buyer_hint;否则取第一个为买方
    buyer = seller = ""
    clean = [n.strip() for n in names if n.strip()]
    if buyer_hint:
        buyer = next((n for n in clean if buyer_hint in n), clean[0] if clean else "")
        seller = next((n for n in clean if n != buyer and buyer_hint not in n), "")
    elif len(clean) >= 2:
        buyer, seller = clean[0], clean[1]
    elif clean:
        buyer = clean[0]
    def _valid(s):  # 合法公司名:无数字、含企业后缀、够长、非银行(开户行)
        if not s or len(s) < 5 or re.search(r"\d", s):
            return False
        if re.search(r"(银行|支行|分行)", s):  # 开户行不是销售方
            return False
        return bool(re.search(r"(公司|酒店|中心|餐饮|店|厂|社|超市|商行)", s))
    if not _valid(seller):  # 模板1:名称单独成行,公司名作裸行出现;或主解析抓到杂串
        comps = re.findall(r"([一-龥（）()]*(?:酒店|公司|中心|餐饮管理|餐饮|科技|休闲)[一-龥（）()]*(?:公司|酒店|中心|有限公司)?)", t)
        cand = [c.strip() for c in comps if (not buyer_hint or buyer_hint not in c) and _valid(c) and c != buyer]
        if cand:
            seller = cand[0]  # 销售方在开户行等信息之前出现,取首个有效
    return {
        "inv_no": inv.group(1) if inv else "",
        "date": f"{date.group(1)}-{date.group(2)}-{date.group(3)}" if date else "",
        "buyer": buyer, "seller": seller,
        "buyer_tax": taxids[0] if taxids else "",
        "seller_tax": taxids[1] if len(taxids) > 1 else "",
        "total": total,
        "rate": rate.group(1)+"%" if rate else "",
        "project": proj.group(1).strip() if proj else "",
    }

# ---------- Chrome headless 渲染 HTML → PDF ----------
def find_chrome():
    cands = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome", "/usr/bin/chromium",
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    return None

def render_pdf(html_path, pdf_path, chrome=None):
    chrome = chrome or find_chrome()
    if not chrome:
        raise RuntimeError("未找到 Chrome/Edge,无法渲染 PDF")
    subprocess.run([chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf_path}", f"file:///{html_path}"],
                   check=True, capture_output=True)
    return pdf_path
