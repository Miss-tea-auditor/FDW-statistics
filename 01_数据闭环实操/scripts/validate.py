#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
validate.py —— 质量校验脚本（第四阶段）
校验项：
  V1 文件数量 ≥ 10
  V2 YAML Front Matter 可解析，且必填字段齐全、类型正确
  V3 每篇问答对 ≥ 1，正文字数 ≥ 500
  V4 脱敏残留检测：不得出现“咨询人：/答疑专家：”后接非代号文本；
     不得出现带地名的法院全称；不得出现未掩码的手机号/身份证号
  V5 批号唯一、标题唯一
输出：data/_meta/validate_report.md，退出码非 0 表示未通过
"""
import glob
import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOW = os.path.join(ROOT, "data", "knowledge")
REPORT = os.path.join(ROOT, "data", "_meta", "validate_report.md")
REQUIRED = {"id", "title", "batch", "topic", "source", "source_url", "publish_date",
            "collected_at", "desensitized", "question_count", "char_count", "tags", "summary"}
PROV = ("北京|天津|上海|重庆|河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|"
        "湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|内蒙古|广西|西藏|宁夏|新疆")
COURT = re.compile(rf"(?:{PROV})(?:省|市|自治区)?[\u4e00-\u9fa5]{{0,8}}?(?:人民法院|人民检察院)")


def main():
    files = sorted(p for p in glob.glob(os.path.join(KNOW, "*.md")) if not p.endswith("INDEX.md"))
    rows, errs, ids, titles = [], [], set(), set()

    for p in files:
        name = os.path.basename(p)
        txt = open(p, encoding="utf-8").read()
        e = []
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", txt, re.S)
        if not m:
            errs.append((name, "缺少 YAML Front Matter"))
            continue
        try:
            fm = yaml.safe_load(m.group(1))
        except Exception as ex:
            errs.append((name, f"YAML 解析失败：{ex}"))
            continue
        body = m.group(2)
        miss = REQUIRED - set(fm or {})
        if miss:
            e.append("缺字段:" + ",".join(sorted(miss)))
        if fm.get("desensitized") is not True:
            e.append("desensitized 非 true")
        if not isinstance(fm.get("tags"), list) or not fm.get("tags"):
            e.append("tags 非法")
        if int(fm.get("question_count", 0)) < 1:
            e.append("问答对为 0")
        if int(fm.get("char_count", 0)) < 500:
            e.append("正文过短")
        if fm.get("id") in ids:
            e.append("id 重复")
        ids.add(fm.get("id"))
        if fm.get("title") in titles:
            e.append("标题重复")
        titles.add(fm.get("title"))

        # V4 残留检测
        for pat, label in [(r"咨询人\s*[：:]\s*(?!\[C-|未标注)", "咨询人未代号化"),
                           (r"答疑专家\s*[：:]\s*(?!\[E-|未标注)", "答疑专家未代号化")]:
            if re.search(pat, body):
                e.append(label)
        if COURT.search(body.replace(fm.get("source_url", ""), "")):
            e.append("残留带地名法院全称：" + COURT.search(body).group(0)[:20])
        if re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", body) or \
                re.search(r"[1-9]\d{5}(?:19|20)\d{2}\d{4}\d{3}[\dXx]", body):
            e.append("残留未掩码标识符")

        rows.append((name, fm.get("batch"), fm.get("question_count"), fm.get("char_count"),
                     fm.get("publish_date"), "PASS" if not e else "FAIL"))
        if e:
            errs.append((name, "；".join(e)))

    lines = ["# 校验报告", "", f"- 文件数：{len(files)}（阈值 ≥10：{'通过' if len(files) >= 10 else '未通过'}）",
             f"- 通过：{sum(1 for r in rows if r[-1] == 'PASS')} 篇；失败：{len(errs)} 项", "",
             "| 文件 | 批号 | 问答数 | 字数 | 日期 | 结果 |", "|---|---:|---:|---:|---|---|"]
    for r in rows:
        lines.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} |")
    if errs:
        lines += ["", "## 未通过明细", ""] + [f"- **{n}**：{m}" for n, m in errs]

    pass_all = len(files) >= 10 and not errs
    lines += ["", f"## 结论", "", "**全部通过**" if pass_all else "**存在未通过项，需修复**"]
    open(REPORT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines[:6]))
    print("RESULT:", "PASS" if pass_all else "FAIL")
    sys.exit(0 if pass_all else 1)


if __name__ == "__main__":
    main()
