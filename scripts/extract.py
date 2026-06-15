# -*- coding: utf-8 -*-
"""扫描发票文件夹 → 解析结构化字段 → parsed.json + 逐票图。

用法:
  python extract.py --src <发票文件夹> --out <工作目录> [--buyer-hint 公司简称]

行为:
  - PDF:pymupdf 提取文本,解析发票号/日期/销售方/价税合计(大写法)/税率/类别;渲染首页为 PNG。
  - 图片(jpg/png/webp):无文本层,仅登记到 photos[] 待 Claude 视觉识别后回填字段。
  - 滴滴行程单(文件名含"行程"或正文含"行程单"):单独登记到 itineraries[],不计为发票。
  - 输出 parsed.json: {invoices:[...], photos:[...], itineraries:[...]}
"""
import os, sys, json, argparse, re
import fitz  # pymupdf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rmblib import parse_invoice_text, infer_category

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")

def is_itinerary(name, text):
    return ("行程" in name) or ("行程单" in text) or ("TRIP TABLE" in text)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--buyer-hint", default=None, help="购买方公司简称,辅助区分买卖方")
    ap.add_argument("--dpi", type=int, default=150)
    args = ap.parse_args()
    imgdir = os.path.join(args.out, "_inv_img")
    os.makedirs(imgdir, exist_ok=True)
    invoices, photos, itineraries = [], [], []
    for f in sorted(os.listdir(args.src)):
        path = os.path.join(args.src, f)
        ext = os.path.splitext(f)[1].lower()
        if ext == ".pdf":
            doc = fitz.open(path)
            text = "\n".join(p.get_text() for p in doc)
            if is_itinerary(f, text):
                m = re.search(r"共(\d+)笔行程[，,]\s*([\d.]+)元", text)
                itineraries.append({"file": f, "pages": doc.page_count,
                                    "trips": int(m.group(1)) if m else None,
                                    "total": float(m.group(2)) if m else None})
                doc.close(); continue
            rec = parse_invoice_text(text, args.buyer_hint)
            rec["file"] = f; rec["source"] = "pdf"
            rec["cat"] = infer_category(rec.get("project"))
            png = os.path.join(imgdir, os.path.splitext(f)[0] + ".png")
            doc[0].get_pixmap(dpi=args.dpi).save(png)
            rec["img"] = png
            invoices.append(rec)
            doc.close()
        elif ext in IMG_EXT:
            photos.append({"file": f, "path": path, "source": "photo",
                           "img": path, "needs_vision": True})
    out = {"invoices": invoices, "photos": photos, "itineraries": itineraries}
    with open(os.path.join(args.out, "parsed.json"), "w", encoding="utf-8") as w:
        json.dump(out, w, ensure_ascii=False, indent=1)
    print(f"PDF 发票 {len(invoices)} 张 | 待视觉识别照片 {len(photos)} 张 | 滴滴行程单 {len(itineraries)} 份")
    for r in invoices:
        flag = "" if r["total"] else "  ⚠金额解析失败"
        print(f"  {r['date']} {r['cat']:<6} ¥{r['total'] or 0:>9.2f}  {r['seller'][:20]}{flag}")
    if photos:
        print("照片需 Claude 视觉识别后回填 invoices(发票号/日期/销售方/金额/税率/类别):")
        for p in photos: print(f"  - {p['file']}")

if __name__ == "__main__":
    main()
