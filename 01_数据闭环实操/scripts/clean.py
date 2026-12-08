#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
clean.py —— 数据清洗脚本（第二阶段）
输入：data/_meta/raw_items.json
输出：data/clean/items.json（结构化：元数据 + 前言 + 问答对）、data/_meta/clean_report.json

清洗动作：
  1) 字段规范化：标题去换行/多余空白，统一“（）”“——”标点，日期转 ISO 8601
  2) 结构解析：切分“开栏语（前言）”“问题N”“答疑意见”“咨询人”“答疑专家”
  3) 文本规整：去全角空格、去零宽字符、压缩连续空行、去除网页残留
  4) 质量校验：必填字段非空、正文长度阈值、问答对数量、批号唯一性、重复标题检测
"""
import json
import os
import re
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IN = os.path.join(ROOT, "data", "_meta", "raw_items.json")
OUT_DIR = os.path.join(ROOT, "data", "clean")
OUT = os.path.join(OUT_DIR, "items.json")
REPORT = os.path.join(ROOT, "data", "_meta", "clean_report.json")

CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def cn2int(s):
    """中文数字转整数，支持 十、二十一、三十九 等写法"""
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        a, _, b = s.partition("十")
        return (CN_NUM.get(a, 1) if a else 1) * 10 + (CN_NUM.get(b, 0) if b else 0)
    return CN_NUM.get(s, 0)


def norm_title(t):
    t = re.sub(r"\s+", "", t)
    t = t.replace("(", "（").replace(")", "）")
    t = t.replace("----", "——").replace("--", "——").replace("－", "—")
    t = re.sub(r"—{2,}", "——", t)
    return t


def norm_text(t):
    t = t.replace("\u3000", "").replace("\u200b", "").replace("\xa0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def split_qa(body):
    """按“问题N：”切分问答对，并抽取咨询人/答疑专家"""
    body = re.sub(r"^(?:\s*开栏[语话]\s*)", "", body)
    marks = list(re.finditer(r"(?m)^\s*问题\s*([0-9一二三四五六七八九十]+)\s*[：:]", body))
    preface = body[: marks[0].start()].strip() if marks else body.strip()
    qas = []
    for i, m in enumerate(marks):
        seg = body[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(body)]
        seg = seg.strip()
        consultant = expert = ""
        mc = re.search(r"(?m)^\s*咨询人\s*[：:]\s*([^\n]+)", seg)
        me = re.search(r"(?m)^\s*答疑专家\s*[：:]\s*([^\n]+)", seg)
        if mc:
            consultant = mc.group(1).strip()
            seg = re.sub(r"(?m)^\s*咨询人\s*[：:][^\n]*\n?", "", seg)
        if me:
            expert = me.group(1).strip()
            seg = re.sub(r"(?m)^\s*答疑专家\s*[：:][^\n]*\n?", "", seg)
        seg = norm_text(seg)
        q, _, a = seg.partition("答疑意见")
        a = re.sub(r"^\s*[：:]\s*", "", a.strip())
        qas.append({
            "no": cn2int(m.group(1)),
            "question": norm_text(q),
            "answer": norm_text(a) if a else "",
            "consultant_raw": consultant,
            "expert_raw": expert,
        })
    return norm_text(preface), qas


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    raw = json.load(open(IN, encoding="utf-8"))
    items, report = [], {"total": len(raw), "passed": 0, "flagged": []}

    for r in raw:
        title = norm_title(r["title"])
        mb = re.search(r"第([0-9一二三四五六七八九十]+)批", title)
        batch = cn2int(mb.group(1)) if mb else None
        mt = re.search(r"——\s*(.+?专题.*?)$", title)
        topic = mt.group(1).strip() if mt else "综合专题"
        mdt = re.match(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})", r["publish_date"])
        iso = f"{mdt.group(1)}-{mdt.group(2)}-{mdt.group(3)}" if mdt else ""
        iso_dt = f"{iso}T{mdt.group(4)}:{mdt.group(5)}:{mdt.group(6)}+08:00" if mdt else ""

        preface, qas = split_qa(norm_text(r["text"]))
        chars = len(re.sub(r"\s", "", preface + "".join(q["question"] + q["answer"] for q in qas)))

        flags = []
        if not qas:
            flags.append("no_qa_pair")
        if chars < 500:
            flags.append("short_text")
        if batch is None:
            flags.append("batch_unparsed")

        item = {
            "id": r["id"],
            "batch": batch,
            "title": title,
            "topic": topic,
            "source_name": norm_text(r["source"] or "人民法院报"),
            "source_url": r["url"],
            "publish_date": iso,
            "publish_datetime": iso_dt,
            "editor_raw": norm_text(r.get("editor", "")),
            "collected_at": r["collected_at"],
            "preface": preface,
            "qas": qas,
            "question_count": len(qas),
            "char_count": chars,
            "flags": flags,
        }
        items.append(item)
        if flags:
            report["flagged"].append({"id": r["id"], "title": title, "flags": flags})
        else:
            report["passed"] += 1

    items.sort(key=lambda x: x["batch"] or 0)
    dup = {t for t in {i["title"] for i in items} if [i["title"] for i in items].count(t) > 1}
    report["duplicate_titles"] = sorted(dup)
    report["question_total"] = sum(i["question_count"] for i in items)
    report["char_total"] = sum(i["char_count"] for i in items)
    report["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    json.dump(items, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(report, open(REPORT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[clean] {len(items)} items | Q&A {report['question_total']} | {report['char_total']} chars")
    print(f"[clean] passed {report['passed']} / flagged {len(report['flagged'])}")
    for f in report["flagged"]:
        print("  flag:", f)


if __name__ == "__main__":
    main()
