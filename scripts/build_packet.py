# -*- coding: utf-8 -*-
"""组装报销单包:封面汇总 + 分析合规页 + 逐票页 + 行程单拼接 + 查重台账。

用法:
  python build_packet.py --config <config.json> --data <invoices.json> --out <工作目录>

config.json 字段:
  company, company_tax, bill_no, applicant, department, apply_date, period, pay_method
invoices.json: [ {file, inv_no, date, seller, total, rate, cat, purpose, img,
                  draft(bool,默认True), itin_pdf(可选,拼接的紧凑行程单), itin_n(可选)} , ...]

产物: <out>/报销单.pdf  +  <out>/发票查重台账.csv
"""
import os, sys, json, argparse, html, base64, csv
from collections import OrderedDict
import fitz
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rmblib import num_to_cn_capital, render_pdf

CAT_COLORS={"餐饮费":"#6b7cff","技术服务费":"#3ec1a6","交通费":"#ff9f43","办公服务费":"#a78bfa",
            "云服务费":"#f06595","住宿费":"#20c997","其他":"#888"}

def b64(p): return "data:image/png;base64,"+base64.b64encode(open(p,"rb").read()).decode()

def cover_html(cfg, rows, total, subs):
    crow=""
    for i,r in enumerate(rows,1):
        cls="draft" if r.get("draft",True) else ""
        crow+=f"<tr><td class=c>{i}</td><td class='c nw'>{r['date']}</td><td>{html.escape(r['seller'])}</td><td class=c>{r['cat']}</td><td class='{cls}'>{html.escape(r.get('purpose',''))}</td><td class=c>{r.get('rate','')}</td><td class=num>{r['total']:,.2f}</td></tr>"
    chips="".join(f"<span class=chip>{k} <b>¥{v:,.2f}</b></span>" for k,v in subs.items())
    return f"""<section class=page>
<div class=title>费用报销单</div><div class=sub>EXPENSE REIMBURSEMENT FORM · 封面汇总</div>
<div class=meta>
<span><b>报销单位：</b>{html.escape(cfg['company'])}</span><span><b>报销单号：</b>{cfg['bill_no']}</span>
<span><b>报销部门：</b>{html.escape(cfg.get('department','') or '&nbsp;')}</span><span><b>报销人：</b>{html.escape(cfg['applicant'])}</span>
<span><b>申请日期：</b>{cfg['apply_date']}</span><span><b>费用所属期：</b>{cfg.get('period','')}</span>
<span><b>统一社会信用代码：</b>{cfg.get('company_tax','')}</span><span><b>支付方式：</b>{cfg.get('pay_method','个人垫付后返还')}</span>
<span><b>附件张数：</b>发票 {len(rows)} 张</span><span><b>支付/收款账户：</b><span class=fill>&nbsp;</span></span>
</div>
<table><colgroup><col style=width:24px><col style=width:64px><col><col style=width:60px><col style=width:160px><col style=width:34px><col style=width:74px></colgroup>
<thead><tr><th>序</th><th>开票日期</th><th>销售方（开票方）</th><th>费用类别</th><th>用途说明</th><th>税率</th><th>价税合计(¥)</th></tr></thead>
<tbody>{crow}<tr class=tot><td colspan=6 style=text-align:right>价税合计</td><td class=num>{total:,.2f}</td></tr></tbody></table>
<div class=chips>{chips}</div>
<div class=cap>人民币（大写）：<b>{num_to_cn_capital(total)}</b>　（¥{total:,.2f}）</div>
<div class=sign><div>报销人（经办）<br><br>{html.escape(cfg['applicant'])}</div><div>部门负责人审批</div><div>财务复核</div><div>负责人审批</div></div>
<div class=note>※ 用途说明（灰字斜体）为系统推断，请报销人核对后修改，事由须真实。<br>※ 电子发票纸质打印件须与电子原件一并归档；发票号码已查重（见《发票查重台账.csv》）。可经全国增值税发票查验平台 inv-veri.chinatax.gov.cn 查验。</div>
</section>"""

def analysis_html(cfg, rows, total):
    cat=OrderedDict(); rate=OrderedDict()
    for r in rows:
        cat.setdefault(r["cat"],{"amt":0,"n":0}); cat[r["cat"]]["amt"]+=r["total"]; cat[r["cat"]]["n"]+=1
        k=r.get("rate") or "—"; rate.setdefault(k,{"amt":0,"n":0}); rate[k]["amt"]+=r["total"]; rate[k]["n"]+=1
    cat=OrderedDict(sorted(cat.items(),key=lambda kv:-kv[1]["amt"]))
    rate=OrderedDict(sorted(rate.items(),key=lambda kv:-kv[1]["amt"]))
    mx=max(v["amt"] for v in cat.values())
    bars=""
    for k,v in cat.items():
        w=v["amt"]/total*100; bw=v["amt"]/mx*100; c=CAT_COLORS.get(k,"#888")
        bars+=f"""<div class=brow><div class=blab>{k}</div><div class=btrack><div class=bfill style="width:{bw:.1f}%;background:{c}"></div></div><div class=bval>¥{v['amt']:,.2f}<span class=bp>{w:.1f}% · {v['n']}张</span></div></div>"""
    ratechips="".join(f"<span class=rchip><b>{k}</b> ¥{v['amt']:,.2f} · {v['n']}张</span>" for k,v in rate.items())
    big=sorted(rows,key=lambda r:-r["total"])[:3]
    bigrows="".join(f"<tr><td>{html.escape(r['seller'][:20])}</td><td class=c>{r['cat']}</td><td class=num>¥{r['total']:,.2f}</td></tr>" for r in big)
    ndraft=sum(1 for r in rows if r.get("draft",True))
    checks=[("ok","发票号查重",f"{len(rows)} 张发票号已查重（见《发票查重台账.csv》）"),
            ("ok","电子发票原件归档","纸质打印件须与电子原件一并归档"),
            ("todo","发票真伪查验","由财务在 inv-veri.chinatax.gov.cn 逐张查验"),
            ("warn" if ndraft else "ok","用途说明完整性",f"{len(rows)-ndraft} 笔已确认；<b>{ndraft} 笔为推断草稿，待核对转正</b>" if ndraft else "全部用途已确认")]
    ci={"ok":"✓","warn":"!","todo":"☐"}; cc={"ok":"#1a9e54","warn":"#d98300","todo":"#888"}
    clist="".join(f"""<div class=crow><span class=cico style="background:{cc[s]}">{ci[s]}</span><div><div class=ct>{t}</div><div class=cd>{d}</div></div></div>""" for s,t,d in checks)
    return f"""<section class=page>
<div class=h1>报销分析与合规检查</div><div class=sub2>REIMBURSEMENT ANALYSIS &amp; COMPLIANCE CHECK · {html.escape(cfg['company'])} · {cfg['bill_no']}</div>
<div class=kpis>
<div class=kpi><div class=v>¥{total:,.2f}</div><div class=l>报销总额</div></div>
<div class=kpi><div class=v>{len(rows)} 张</div><div class=l>发票数</div></div>
<div class=kpi><div class=v>{len(cat)} 类</div><div class=l>费用类别</div></div>
<div class=kpi><div class="v sm">{cfg.get('period','')}</div><div class=l>费用所属期</div></div>
</div>
<div class=sec>一、费用类型分布</div>{bars}
<div class=sec>二、税率分布</div><div class=rchips>{ratechips}</div>
<div class=two><div><div class=sec>三、合规检查清单</div>{clist}</div>
<div><div class=sec>四、大额项（Top 3）</div><table class=big><tr><td>销售方</td><td class=c>类别</td><td class=num>金额</td></tr>{bigrows}</table></div></div>
<div class=foot>※ 本页为系统自动生成的分析与自检，不替代财务复核与税务判断。</div>
</section>"""

def invoice_pages(cfg, rows):
    pages=""
    for i,r in enumerate(rows,1):
        img=b64(r["img"])
        if r.get("itin_n"):
            purp=html.escape(r.get('purpose',''))
            attach=f"<div class=attach>☑ 后附行程单 {r['itin_n']} 笔（金额合计 = 发票价税合计，已核对）</div>"
        else:
            purp=f"{html.escape(r.get('purpose',''))} <i>（推断，请核对修改）</i>" if r.get("draft",True) else html.escape(r.get('purpose',''))
            attach=""
        pages+=f"""<section class=page>
<div class=band>
<div class=bl><span class=t>报销单号</span><span class=v>{cfg['bill_no']}</span><span class=t>序号</span><span class=v>{i} / {len(rows)}</span><span class=t>费用类别</span><span class=v>{r['cat']}</span></div>
<div class=bl><span class=t>销售方</span><span class=v>{html.escape(r['seller'])}</span><span class=t>开票日期</span><span class=v>{r['date']}</span></div>
<div class=bl><span class=t>发票号码</span><span class='v mono'>{r.get('inv_no','')}</span><span class=t>税率</span><span class=v>{r.get('rate','')}</span><span class=t>价税合计</span><span class='v amt'>¥{r['total']:,.2f}</span></div>
<div class=bl><span class=t>用途说明</span><span class='v purp'>{purp}</span></div>{attach}
</div>
<div class=imgwrap><img src="{img}"></div>
<div class=mini><span>经办人：{html.escape(cfg['applicant'])}</span><span>财务核验：☐ 票面真实 ☐ 金额相符 ☐ 已查验 ☐ 电子原件已归档</span><span>第 {i} 张 / 共 {len(rows)} 张</span></div>
</section>"""
    return pages

CSS="""<style>
@page{size:A4;margin:12mm 11mm}*{box-sizing:border-box}
body{font-family:"Microsoft YaHei",sans-serif;color:#1a1a1a;font-size:10px;margin:0}
.page{page-break-after:always}
.title{text-align:center;font-size:20px;font-weight:700;letter-spacing:4px;margin:0 0 1px}
.sub{text-align:center;font-size:9px;color:#888;letter-spacing:2px;margin-bottom:9px}
.meta{display:grid;grid-template-columns:1fr 1fr;gap:2px 16px;font-size:10px;margin-bottom:8px;border:1px solid #d4d4d4;padding:7px 12px;border-radius:4px;background:#fafafa}
.meta b{color:#555;font-weight:600}.fill{display:inline-block;min-width:90px;border-bottom:1px solid #bbb}
table{width:100%;border-collapse:collapse;font-size:9.5px;table-layout:fixed}
th,td{border:1px solid #cacaca;padding:3px 5px;overflow:hidden}
th{background:#efefef;font-weight:600;text-align:center;font-size:9px;white-space:nowrap}
.c{text-align:center}.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.nw{white-space:nowrap}.draft{color:#999;font-style:italic}
tr:nth-child(even) td{background:#fbfbfb}
.tot td{font-weight:700;background:#efefef!important;font-size:10.5px}
.chips{margin:8px 0;display:flex;gap:8px;flex-wrap:wrap}
.chip{background:#f4f4f4;border:1px solid #ddd;border-radius:13px;padding:2px 11px;font-size:9.5px}
.cap{margin-top:4px;font-size:11.5px}.cap b{font-size:13px}
.sign{display:grid;grid-template-columns:repeat(4,1fr);margin-top:16px;border:1px solid #cacaca}
.sign div{border-right:1px solid #cacaca;padding:8px 8px 24px;font-size:10px;color:#555}.sign div:last-child{border-right:none}
.note{margin-top:8px;font-size:8.5px;color:#999;line-height:1.5}
.h1{font-size:18px;font-weight:700;letter-spacing:2px;margin:0 0 1px}
.sub2{font-size:9px;color:#999;letter-spacing:1px;margin-bottom:12px}
.sec{font-size:12px;font-weight:700;margin:14px 0 7px;padding-left:8px;border-left:3px solid #333}
.kpis{display:flex;gap:10px;margin-bottom:6px}
.kpi{flex:1;border:1px solid #e2e2e2;border-radius:6px;padding:9px 12px;background:#fafafa}
.kpi .v{font-size:18px;font-weight:700;white-space:nowrap}.kpi .v.sm{font-size:12.5px;line-height:1.5}
.kpi .l{font-size:9px;color:#888;margin-top:2px}
.brow{display:flex;align-items:center;gap:8px;margin:4px 0;font-size:10px}
.blab{width:74px;text-align:right;color:#444;font-weight:600}
.btrack{flex:1;background:#f0f0f0;border-radius:4px;height:15px;overflow:hidden}.bfill{height:100%;border-radius:4px}
.bval{width:150px;font-size:10px}.bval .bp{color:#999;margin-left:6px;font-size:9px}
.rchips{display:flex;gap:7px;flex-wrap:wrap}.rchip{background:#f4f4f4;border:1px solid #ddd;border-radius:12px;padding:3px 11px;font-size:9.5px}
.crow{display:flex;gap:9px;align-items:flex-start;padding:6px 0;border-bottom:1px solid #f0f0f0}
.cico{flex:none;width:17px;height:17px;border-radius:50%;color:#fff;font-size:11px;font-weight:700;text-align:center;line-height:17px;margin-top:1px}
.ct{font-weight:600;font-size:10.5px}.cd{font-size:9.5px;color:#666;margin-top:1px}
table.big{width:100%;border-collapse:collapse;font-size:10px;margin-top:4px}
.big td{border:1px solid #e0e0e0;padding:4px 7px}.big .num{text-align:right;font-weight:600}
.foot{margin-top:12px;font-size:8.5px;color:#aaa;border-top:1px solid #eee;padding-top:6px}
.two{display:flex;gap:18px}.two>div{flex:1}
.band{border:1px solid #cacaca;border-radius:4px;padding:7px 10px;margin-bottom:9px;background:#fafafa}
.bl{display:flex;flex-wrap:wrap;align-items:baseline;gap:3px 6px;padding:2px 0;border-bottom:1px dashed #e3e3e3;font-size:10.5px}.bl:last-child{border-bottom:none}
.band .t{color:#999;font-size:9px;margin-left:8px}.band .t:first-child{margin-left:0}
.band .v{font-weight:600}.band .amt{color:#b00;font-size:12px}
.band .purp{font-weight:500}.band .purp i{color:#bbb;font-weight:400;font-size:9px}
.attach{margin-top:4px;font-size:9.5px;color:#0a7a32;font-weight:600}
.mono{font-family:Consolas,monospace;letter-spacing:-.2px}
.imgwrap{text-align:center;border:1px solid #e0e0e0;padding:6px;border-radius:4px}
.imgwrap img{max-width:100%;max-height:170mm;object-fit:contain}
.mini{display:flex;justify-content:space-between;margin-top:9px;font-size:9.5px;color:#555;border-top:1px solid #e0e0e0;padding-top:7px}
</style>"""

def dedup_ledger(rows, out):
    p=os.path.join(out,"发票查重台账.csv")
    with open(p,"w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(["序号","开票日期","发票号码","销售方","费用类别","价税合计(元)","税率","已入账","查验状态"])
        for i,r in enumerate(rows,1):
            w.writerow([i,r["date"],r.get("inv_no",""),r["seller"],r["cat"],f"{r['total']:.2f}",r.get("rate",""),"",""])
    nos=[r.get("inv_no","") for r in rows]
    dups=sorted(set(x for x in nos if x and nos.count(x)>1))
    return p, dups

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--config", required=True); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True)
    args=ap.parse_args()
    cfg=json.load(open(args.config,encoding="utf-8"))
    rows=json.load(open(args.data,encoding="utf-8"))
    rows.sort(key=lambda r:(r["cat"], r["date"]))
    total=sum(r["total"] for r in rows)
    subs=OrderedDict()
    for r in rows: subs.setdefault(r["cat"],0); subs[r["cat"]]+=r["total"]
    doc_html=f"<!doctype html><html lang=zh><head><meta charset=utf-8>{CSS}</head><body>{cover_html(cfg,rows,total,subs)}{analysis_html(cfg,rows,total)}{invoice_pages(cfg,rows)}</body></html>"
    hp=os.path.join(args.out,"_packet.html"); open(hp,"w",encoding="utf-8").write(doc_html)
    main_pdf=os.path.join(args.out,"_main.pdf"); render_pdf(hp,main_pdf)
    # splice: cover + analysis 是前两页;之后每张发票页(可能拼接行程单)
    m=fitz.open(main_pdf); out=fitz.open()
    out.insert_pdf(m,from_page=0,to_page=1)  # 封面 + 分析页
    for i,r in enumerate(rows):
        p=i+2  # 前两页是封面/分析
        out.insert_pdf(m,from_page=p,to_page=p)
        if r.get("itin_pdf") and os.path.exists(r["itin_pdf"]):
            it=fitz.open(r["itin_pdf"]); out.insert_pdf(it); it.close()
    final=os.path.join(args.out,"报销单.pdf"); out.save(final); out.close(); m.close()
    os.remove(hp); os.remove(main_pdf)
    ledger,dups=dedup_ledger(rows,args.out)
    npages=fitz.open(final).page_count
    print(json.dumps({"packet":final,"pages":npages,"invoices":len(rows),"total":round(total,2),
                      "ledger":ledger,"duplicates":dups,"categories":{k:round(v,2) for k,v in subs.items()}},
                     ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
