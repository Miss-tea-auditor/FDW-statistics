#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
collect.py —— 数据闭环实操 · 采集脚本（第一阶段）
目标数据源：中华人民共和国最高人民法院官网 https://www.court.gov.cn/index.html
目标栏目  ：《法答网精选答问》（人民法院报 / 最高人民法院研究室）
采集方式  ：站内搜索接口 + 详情页 HTTP GET（urllib，标准库，无第三方依赖）

输出：
  data/_meta/list.json        采集清单（标题 / URL / 日期）
  data/raw_html/<id>.html     原始 HTML（保留证据链，便于复现与校验）
  data/_meta/raw_items.json   解析后的结构化原文（清洗前）
"""
import json
import re
import time
import urllib.parse
import urllib.request
import os
from datetime import datetime, timezone, timedelta

BASE = "https://www.court.gov.cn"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_HTML = os.path.join(ROOT, "data", "raw_html")
META = os.path.join(ROOT, "data", "_meta")
KEYWORD = "法答网精选答问"
LIMIT = 20          # 目标文件数上限（作业要求 >= 10，取 20 篇构建可检索语料）
CST = timezone(timedelta(hours=8))


def fetch(url, retry=3):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": BASE + "/index.html"})
    for i in range(retry):
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                raw = r.read()
            for enc in ("utf-8", "gb18030"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", "ignore")
        except Exception as e:
            if i == retry - 1:
                raise
            time.sleep(2 * (i + 1))


def discover():
    """通过站内搜索翻页发现《法答网精选答问》全部批次链接"""
    seen, items = set(), []
    for page in range(1, 6):
        url = f"{BASE}/search.html?content={urllib.parse.quote(KEYWORD)}" + (f"&page={page}" if page > 1 else "")
        html = fetch(url)
        blocks = re.findall(
            r'<a title="(.*?)" target="_blank" href="/zixun/xiangqing/(\d+)\.html">.*?</a>.*?<i class="date">(.*?)</i>',
            html, re.S)
        if not blocks:
            break
        new = 0
        for _t, pid, date in blocks:
            if pid in seen:
                continue
            seen.add(pid)
            items.append({"id": pid, "url": f"{BASE}/zixun/xiangqing/{pid}.html", "search_date": date.strip()})
            new += 1
        print(f"[discover] page {page}: +{new}, total {len(items)}")
        if new == 0:
            break
        time.sleep(1)
    return items[:LIMIT]


def text_of(frag):
    frag = re.sub(r"<br\s*/?>", "\n", frag, flags=re.I)
    frag = re.sub(r"</p\s*>", "\n\n", frag, flags=re.I)
    frag = re.sub(r"<[^>]+>", "", frag)
    frag = frag.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
    lines = [ln.replace("\u3000", " ").strip() for ln in frag.split("\n")]
    out, blank = [], True
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def parse(pid, html):
    title = text_of(re.search(r'<div class="title">(.*?)</div>', html, re.S).group(1))
    mes = re.search(r'<div class="clearfix detail_mes">(.*?)</div>\s*<div class="txt', html, re.S).group(1)
    source = text_of(re.search(r"来源：(.*?)</li>", mes, re.S).group(1))
    pubdate = text_of(re.search(r"发布时间：(.*?)</li>", mes, re.S).group(1))
    # 正文位于 <div class="txt_txt" id="zoom"> 内，以 <div class="txt_etr">（责任编辑）为结束锚点
    body_html = html.split('<div class="txt_txt" id="zoom">', 1)[1].split('<div class="txt_etr">', 1)[0]
    editor = text_of(re.search(r'责任编辑：(.*?)</span>', html, re.S).group(1)) if '责任编辑：' in html else ""
    return {"id": pid, "title": title, "source": source, "publish_date": pubdate,
            "editor": editor, "text": text_of(body_html)}


def main():
    os.makedirs(RAW_HTML, exist_ok=True)
    os.makedirs(META, exist_ok=True)
    items = discover()
    parsed = []
    for it in items:
        path = os.path.join(RAW_HTML, it["id"] + ".html")
        if os.path.exists(path):
            html = open(path, encoding="utf-8", errors="ignore").read()
        else:
            html = fetch(it["url"])
            open(path, "w", encoding="utf-8").write(html)
            time.sleep(1.5)          # 限速，避免对政务站点造成压力
        rec = parse(it["id"], html)
        rec["url"] = it["url"]
        rec["collected_at"] = datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S%z")
        rec["chars"] = len(rec["text"])
        parsed.append(rec)
        print(f"[fetch] {it['id']} {rec['publish_date']} {rec['title']} ({rec['chars']} chars)")

    json.dump(items, open(os.path.join(META, "list.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(parsed, open(os.path.join(META, "raw_items.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n[done] {len(parsed)} items, raw html -> data/raw_html/")


if __name__ == "__main__":
    main()
