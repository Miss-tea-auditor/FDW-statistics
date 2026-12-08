#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
desensitize.py —— 脱敏与知识化脚本（第三阶段）
输入：data/clean/items.json
输出：
  data/knowledge/*.md              带 YAML Front Matter 的独立知识文件（每批次一篇）
  data/knowledge/INDEX.md          语料索引表
  data/_meta/entity_map.json       实体映射表（仅存代码 + SHA-256 指纹，不落库原文）
  data/_meta/desensitize_report.md 脱敏审计报告

脱敏策略（policy v1.0）
  P1 自然人姓名      咨询人 / 答疑专家 / 责任编辑 → [咨询人-xx] / [专家-xx] / [责编-xx]；
                     正文中同名（含“姓 名”含空格写法）一并抹除
  P2 司法机关全称    带地名限定的法院名称 → 按层级泛化：
                     某高级人民法院 / 某中级人民法院 / 某海事法院 / 某互联网法院 / 某地人民法院
  P3 市场主体        ××有限责任公司 / 股份有限公司 / 集团有限公司 → 某公司
  P4 直接标识符      身份证号 / 手机号 / 银行卡号 / 统一社会信用代码 / 邮箱 → 类型化掩码
  白名单：最高人民法院、各级人民法院、受诉人民法院等无地名限定的层级概念；
         《……》内法律、行政法规、司法解释名称整段保护，不参与替换
"""
import hashlib
import json
import os
import re
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IN = os.path.join(ROOT, "data", "clean", "items.json")
KNOW = os.path.join(ROOT, "data", "knowledge")
META = os.path.join(ROOT, "data", "_meta")

PROV = ("北京|天津|上海|重庆|河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|"
        "湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|内蒙古|广西|西藏|宁夏|新疆|台湾|香港|澳门")
LEVELS = ["高级人民法院", "中级人民法院", "海事法院", "知识产权法院", "互联网法院", "金融法院",
          "铁路运输法院", "人民法庭", "人民法院", "人民检察院"]
GENERIC_ORG = {"最高", "各级", "基层", "地方", "人民", "专门", "上级", "下级", "同级", "受诉", "原审",
               "一审", "二审", "再审", "执行", "有管辖权", "管辖", "本", "该", "相关", "作出", "受理",
               "全国", "中华人民共和国最高"}
COMPANY_BLOCK = {"公司", "分公司", "子公司", "母公司", "总公司", "该公司", "本公司", "上述公司",
                 "用人单位", "单位", "企业", "有限公司", "有限责任公司"}


def sha8(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]


class Desensitizer:
    def __init__(self):
        self.entities = {}
        self.counter = {}
        self.person_pairs = []      # (plain, code)

    def register(self, plain, etype, prefix):
        fp = sha8(plain)
        for code, info in self.entities.items():
            if info["sha256"] == fp and info["type"] == etype:
                info["hits"] += 1
                return code
        self.counter[etype] = self.counter.get(etype, 0) + 1
        code = f"[{prefix}-{self.counter[etype]:02d}]"
        self.entities[code] = {"type": etype, "sha256": fp, "len": len(plain), "hits": 1}
        return code

    # ---------- 字段拆分 ----------
    ORG_TAILS = "庭室局厅处科部院办中心组队）)"

    @classmethod
    def split_org_person(cls, s):
        """从“单位 + 姓名”字符串中切出 (单位, 姓名)，兼容姓名含空格、单位含括号的写法"""
        s = re.sub(r"\s+", " ", (s or "").strip())
        if not s:
            return "", ""
        if " " in s:
            org, tail = s.rsplit(" ", 1)
            name = tail.strip()
            if 2 <= len(name) <= 4 and not any(c in cls.ORG_TAILS for c in name):
                return org.strip(), name
        cut = -1
        for i, ch in enumerate(s):
            if ch in cls.ORG_TAILS:
                cut = i
        if cut >= 0:
            rest = s[cut + 1:].strip()
            if 2 <= len(rest) <= 4 and not any(c in cls.ORG_TAILS for c in rest):
                return s[:cut + 1].strip(), rest
        return s, ""

    @staticmethod
    def is_regional(prefix, level):
        if re.search(r"(省|市|县|区|州|盟|旗|自治区|特别行政区)", prefix):
            return True
        if re.match(rf"^(?:{PROV})", prefix):
            return True
        if level != "人民法院" and prefix not in GENERIC_ORG and 2 <= len(prefix) <= 12:
            return True
        return False

    # ---------- 人名 ----------
    def add_person(self, raw, etype, prefix):
        org, name = self.split_org_person(raw)
        plain = (name or "").replace(" ", "")
        if len(plain) < 2:
            return "", org
        code = self.register(plain, etype, prefix)
        self.person_pairs.append((plain, code))
        if " " in name:
            self.person_pairs.append((name, code))
            self.person_pairs.append((plain[0] + " " + plain[1:], code))
        return code, org

    # ---------- 文本脱敏 ----------
    def mask_text(self, text):
        if not text:
            return text
        for plain, code in sorted(self.person_pairs, key=lambda x: -len(x[0])):
            text = text.replace(plain, code)

        books = []

        def hold(m):
            books.append(m.group(0))
            return f"\u0001{len(books) - 1}\u0001"

        text = re.sub(r"《[^》]{1,80}》", hold, text)

        def repl_court(m):
            full = m.group(0)
            level = next((l for l in LEVELS if full.endswith(l)), "人民法院")
            prefix = full[: -len(level)].strip()
            if not self.is_regional(prefix, level):
                return full
            self.register(full, "司法机关", "J")
            return "某" + level if level != "人民法院" else "某地人民法院"

        text = re.sub(rf"[\u4e00-\u9fa5]{{2,20}}?(?:{'|'.join(LEVELS)})", repl_court, text)

        def repl_company(m):
            span = m.group(0)
            if span.endswith("某公司") or "某公司" in span:
                return span
            head = ""
            while span and span[0] in "诉与和及等的该本对向在为":
                head, span = head + span[0], span[1:]
            core = re.sub(r"(?:有限责任公司|股份有限公司|有限公司|集团有限公司|集团公司)$", "", span)
            if len(core) < 2 or core in COMPANY_BLOCK:
                return head + span
            self.register(m.group(0), "市场主体", "M")
            return head + "某公司"

        # 仅匹配含“有限/股份/集团”的企业全称，且整体（含括号字号）一次性泛化，避免残留片碎字号
        text = re.sub(r"[\u4e00-\u9fa5（）()]{2,24}?(?:有限责任公司|股份有限公司|有限公司|集团有限公司|集团公司)",
                      repl_company, text)

        text = re.sub(r"[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]",
                      "[身份证号已脱敏]", text)
        text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已脱敏]", text)
        text = re.sub(r"(?<!\d)\d{16,19}(?!\d)", "[银行账号已脱敏]", text)
        text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[邮箱已脱敏]", text)
        text = re.sub(r"(?<![0-9A-Z])[0-9A-HJ-NPQRTUWXY]{18}(?![0-9A-Z])", "[统一社会信用代码已脱敏]", text)

        return re.sub(r"\u0001(\d+)\u0001", lambda m: books[int(m.group(1))], text)


def yaml_scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(yaml_scalar(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def fname_of(it):
    topic = it["topic"] if it["topic"] != "综合专题" else "综合专题"
    topic = topic.replace("（", "(").replace("）", ")")
    return f"fada-{it['batch']:03d}-{topic}.md"


def build(it, ds):
    # 1) 先登记本批次的自然人，便于正文同名抹除
    for q in it["qas"]:
        ds.add_person(q["consultant_raw"], "咨询人姓名", "C")
        ds.add_person(q["expert_raw"], "答疑专家姓名", "E")
    if it.get("editor_raw"):
        ds.add_person(it["editor_raw"], "责任编辑姓名", "ED")

    # 2) 正文
    body = ["## 开栏语", "", ds.mask_text(it["preface"]) if it["preface"] else "（本批未附开栏语）", ""]
    for q in it["qas"]:
        body += [f"## 问题{q['no']}", "", ds.mask_text(q["question"]), "", "**答疑意见**", "",
                 ds.mask_text(q["answer"]), ""]
        ccode, corg = ds.add_person(q["consultant_raw"], "咨询人姓名", "C")
        ecode, eorg = ds.add_person(q["expert_raw"], "答疑专家姓名", "E")
        body.append(f"> 咨询人：{ccode or '未标注'}（{ds.mask_text(corg) if corg else '未标注'}）")
        body.append(f"> 答疑专家：{ecode or '未标注'}（{ds.mask_text(eorg) if eorg else '未标注'}）")
        body.append("")
    body += ["---", f"*收录时间：{it['collected_at']}；原文地址：{it['source_url']}；"
                    f"已按 policy v1.0 完成主体名称脱敏。*", ""]
    body_md = "\n".join(body)
    codes = sorted(set(re.findall(r"\[(?:C|E|ED|J|M)-\d+\]", body_md)))

    summary_src = ds.mask_text(it["qas"][0]["answer"]).replace("\n", " ") if it["qas"] else ""
    summary = (summary_src[:110] + "……") if len(summary_src) > 110 else summary_src

    fm = {
        "id": f"fada-{it['batch']:03d}",
        "title": ds.mask_text(it["title"]),
        "batch": it["batch"],
        "topic": it["topic"],
        "source": ds.mask_text(it["source_name"]),
        "source_url": it["source_url"],
        "publish_date": it["publish_date"],
        "collected_at": it["collected_at"],
        "collector": "collect.py v1.0",
        "cleaner": "clean.py v1.0",
        "desensitized": True,
        "desensitize_policy": "desensitize.py v1.0",
        "entity_codes": codes,
        "entity_code_count": len(codes),
        "question_count": it["question_count"],
        "char_count": it["char_count"],
        "language": "zh-CN",
        "tags": ["法答网", "精选答问", f"第{it['batch']}批", it["topic"]],
        "summary": summary,
        "license": "政府公开信息；仅用于学习研究，不构成裁判依据",
    }

    head = ["---"] + [f"{k}: {yaml_scalar(v)}" for k, v in fm.items()] + ["---", ""]
    md = "\n".join(head) + f"# {ds.mask_text(it['title'])}\n\n" + body_md
    return fname_of(it), md, fm


def main():
    os.makedirs(KNOW, exist_ok=True)
    os.makedirs(META, exist_ok=True)
    items = json.load(open(IN, encoding="utf-8"))
    ds = Desensitizer()
    files = []
    for it in items:
        fname, md, fm = build(it, ds)
        open(os.path.join(KNOW, fname), "w", encoding="utf-8").write(md)
        files.append({"file": fname, "fm": fm})

    idx = ["# 语料索引 · 《法答网精选答问》", "",
           f"- 文件数：**{len(files)}** 篇（作业要求 ≥10）",
           f"- 问答对：**{sum(f['fm']['question_count'] for f in files)}** 组",
           f"- 总字数（去空白）：**{sum(f['fm']['char_count'] for f in files)}**",
           f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}", "",
           "| # | 批号 | 专题 | 问答数 | 字数 | 发布日期 | 文件 |",
           "|---:|---:|---|---:|---:|---|---|"]
    for i, f in enumerate(sorted(files, key=lambda x: x["fm"]["batch"]), 1):
        fm = f["fm"]
        idx.append(f"| {i} | {fm['batch']} | {fm['topic']} | {fm['question_count']} | "
                   f"{fm['char_count']} | {fm['publish_date']} | [{f['file']}](./{f['file']}) |")
    open(os.path.join(KNOW, "INDEX.md"), "w", encoding="utf-8").write("\n".join(idx) + "\n")

    ent = {"policy": "v1.0", "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
           "note": "仅存代号与 SHA-256 前 8 位指纹，不保存原文，避免映射表本身成为新的泄露源",
           "entities": ds.entities}
    json.dump(ent, open(os.path.join(META, "entity_map.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    by_type = {}
    for code, info in ds.entities.items():
        by_type.setdefault(info["type"], []).append((code, info))
    lines = ["# 脱敏审计报告", "",
             f"- 生成时间：{ent['generated_at']}",
             "- 脱敏策略：policy v1.0（规则式替换 + 白名单保护）",
             f"- 处理文件：{len(files)} 篇",
             f"- 命中并替换实体：{len(ds.entities)} 个", "",
             "## 一、分类统计", "", "| 类型 | 命中数 |", "|---|---:|"]
    for t, arr in by_type.items():
        lines.append(f"| {t} | {len(arr)} |")
    lines += ["", "## 二、实体清单（指纹化，不含原文）", "",
              "| 代号 | 类型 | 原文指纹(SHA-256前8) | 字符数 | 命中次数 |", "|---|---|---|---:|---:|"]
    for code, info in ds.entities.items():
        lines.append(f"| `{code}` | {info['type']} | `{info['sha256']}` | {info['len']} | {info['hits']} |")
    open(os.path.join(META, "desensitize_report.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"[desensitize] {len(files)} files | entities {len(ds.entities)} | codes/file avg "
          f"{sum(f['fm']['entity_code_count'] for f in files) / len(files):.1f}")


if __name__ == "__main__":
    main()
