# -*- coding: utf-8 -*-
"""滴滴行程单处理:全量提取 → 金额勾稽 → 紧凑重制 PDF → 异常扫描与公私拆分。

用法:
  python itinerary.py --itin <行程单.pdf> --out <工作目录> [--invoice-total 6027.15] [--city 北京市]

输出:
  - <out>/_itin_<stem>.pdf  紧凑重制版(原版多页 → 2-3 页),数据逐笔保真
  - stdout: 笔数/合计、与发票勾稽结果、异常分类(住宅通勤/商场/餐厅/周末/深夜)、公私拆分金额
合规:重制版便于阅读;滴滴原版 PDF 仍作原件存档。
"""
import os, sys, json, argparse, re, html
import fitz
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rmblib import render_pdf

# 通用类型关键词(不含具体商户/地名,适配任意批次)
RESID=["雅苑","小区","公寓","花园","府邸","别墅","家园","住宅","小区","苑","府"]
LEISURE=["商场","购物中心","百货","广场","奥莱","商城","景区","公园","温泉","酒吧","KTV","会所","影城","电影院","度假","游乐","健身"]
DINING=["餐厅","酒楼","餐饮","烤鸭","食府","菜馆","火锅","咖啡","茶","美食","小吃","食品店"]
BIZ=["产业园","科技园","学校","信息技术","写字楼","大厦","园区","客户","公司","机场","航站楼","办公"]

def extract_trips(path):
    doc=fitz.open(path); rows=[]; full=""
    for pg in doc:
        full+=pg.get_text()
        for tb in pg.find_tables():
            for r in tb.extract():
                rows.append([(c or "").replace("\n","") for c in r])
    doc.close()
    trips=[r for r in rows if r and re.fullmatch(r"\d+", r[0].strip())]
    rng=re.search(r"行程起止日期：([\d-]+)\s*至\s*([\d-]+)", full)
    return trips, (rng.group(1), rng.group(2)) if rng else ("","")

def build_compact(trips, rng, city, title):
    total=sum(float(t[7]) for t in trips)
    tr=""
    for t in trips:
        seq,car,dtw,c,a,b,km,amt=t[0],t[1],t[2],t[3],t[4],t[5],t[6],t[7]
        m=re.match(r"(\d{2}-\d{2})\s+(\d{2}:\d{2})\s+(周.)", dtw)
        d,tm,wd=(m.group(1),m.group(2),m.group(3)) if m else (dtw,"","")
        tr+=f"<tr><td class=c>{seq}</td><td class='c nw'>{d}</td><td class='c nw'>{tm}</td><td class=c>{wd}</td><td>{html.escape(a)}</td><td>{html.escape(b)}</td><td class=num>{km}</td><td class=num>{amt}</td></tr>"
    return total, f"""<!doctype html><html lang=zh><head><meta charset=utf-8><style>
@page{{size:A4;margin:10mm 9mm}}*{{box-sizing:border-box}}
body{{font-family:"Microsoft YaHei",sans-serif;margin:0}}
.ih{{display:flex;justify-content:space-between;align-items:baseline;border-bottom:2px solid #ff7a18;padding-bottom:4px;margin-bottom:5px}}
.logo{{font-size:15px;font-weight:700;color:#ff7a18}}.src{{font-size:8px;color:#aaa}}
.imeta{{font-size:9px;color:#555;margin-bottom:6px}}.imeta b{{color:#1a1a1a}}
table{{width:100%;border-collapse:collapse;font-size:7.6px;table-layout:fixed}}
th,td{{border:1px solid #d2d2d2;padding:1.5px 3px;overflow:hidden}}
th{{background:#fff3ea;font-weight:600;text-align:center}}
.c{{text-align:center}}.num{{text-align:right}}.nw{{white-space:nowrap}}
tr:nth-child(even) td{{background:#fcfcfc}}
.itot td{{font-weight:700;background:#fff3ea!important;text-align:right}}
col.s{{width:20px}}col.d{{width:34px}}col.t{{width:30px}}col.w{{width:24px}}col.k{{width:30px}}col.m{{width:42px}}
</style></head><body>
<div class=ih><span class=logo>滴滴出行 · 行程明细表</span><span class=src>（数据源自滴滴行程报销单，原件存档）</span></div>
<div class=imeta>城市：{city}　|　行程起止：{rng[0]} 至 {rng[1]}　|　共 <b>{len(trips)}</b> 笔　|　合计 <b>¥{total:,.2f}</b></div>
<table><colgroup><col class=s><col class=d><col class=t><col class=w><col><col><col class=k><col class=m></colgroup>
<thead><tr><th>序</th><th>日期</th><th>时间</th><th>周</th><th>起点</th><th>终点</th><th>里程</th><th>金额</th></tr></thead>
<tbody>{tr}<tr class=itot><td colspan=7>合计 {len(trips)} 笔</td><td class=num>{total:,.2f}</td></tr></tbody></table>
</body></html>"""

def scan(trips):
    home=leis=dine=wknd=night=biz=0; ha_amt=0; pers=set(); commute=0; personal=0; bizamt=0
    for t in trips:
        a,b,amt=t[4],t[5],float(t[7])
        dtw=t[2]; m=re.match(r"\d{2}-\d{2}\s+(\d{2}):\d{2}\s+(周.)", dtw)
        h=int(m.group(1)) if m else 12; wd=m.group(2) if m else ""
        is_home=any(k in a or k in b for k in RESID)
        is_leis=any(k in a or k in b for k in LEISURE)
        is_dine=any(k in a or k in b for k in DINING)
        is_biz=any(k in a or k in b for k in BIZ)
        weekend=wd in("周六","周日"); late=h>=22 or h<6
        if is_home: home+=1; ha_amt+=amt
        if is_leis: leis+=1
        if is_dine: dine+=1
        if weekend: wknd+=1
        if late: night+=1
        if is_biz: biz+=1
        if is_biz and not is_home and not is_leis and not is_dine and not weekend:
            bizamt+=amt
        elif is_home and not is_leis and not is_dine and not weekend and 5<h<22:
            commute+=amt
        else:
            personal+=amt
        if is_home or is_leis or is_dine or weekend or late: pers.add(t[0])
    persamt=sum(float(t[7]) for t in trips if t[0] in pers)
    return {"home":home,"leisure":leis,"dining":dine,"weekend":wknd,"night":night,"biz":biz,
            "personal_union_n":len(pers),"personal_union_amt":round(persamt,2),
            "split":{"business":round(bizamt,2),"commute":round(commute,2),"personal":round(personal,2)}}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--itin", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--invoice-total", type=float, default=None)
    ap.add_argument("--city", default="")
    args=ap.parse_args()
    trips,rng=extract_trips(args.itin)
    total,htmlstr=build_compact(trips,rng,args.city,os.path.basename(args.itin))
    stem=os.path.splitext(os.path.basename(args.itin))[0]
    hp=os.path.join(args.out,f"_itin_{stem}.html"); open(hp,"w",encoding="utf-8").write(htmlstr)
    pdf=os.path.join(args.out,f"_itin_{stem}.pdf"); render_pdf(hp,pdf); os.remove(hp)
    npages=fitz.open(pdf).page_count
    recon="—"
    if args.invoice_total is not None:
        recon = "✓ 一致" if abs(total-args.invoice_total)<0.01 else f"✗ 不一致(发票{args.invoice_total})"
    s=scan(trips)
    print(json.dumps({"file":os.path.basename(args.itin),"trips":len(trips),"total":round(total,2),
                      "reconcile":recon,"compact_pdf":pdf,"compact_pages":npages,"scan":s},
                     ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
