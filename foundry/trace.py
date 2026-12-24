"""案件単位で原稿から監査までを読める静的 HTML。"""

import json
import re
from difflib import SequenceMatcher
from html import escape


def diff(before, after):
    # 短い共通の語尾だけを残して読みづらくしないよう、文字種でまとめる。
    def chunks(text):
        return re.findall(
            r"[一-龯々]+|[ぁ-ん]+?(?=お[一-龯]|[^ぁ-ん]|$)|[ァ-ヶー]+|[0-9]+|.", text, re.S
        )

    before, after = chunks(before), chunks(after)
    old, new = [], []
    for tag, i, j, k, end in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        a, b = escape("".join(before[i:j])), escape("".join(after[k:end]))
        old.append(f"<del>{a}</del>" if a and tag != "equal" else a)
        new.append(f"<ins>{b}</ins>" if b and tag != "equal" else b)
    return "".join(old), "".join(new)


HEAD = """<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>入稿前の確認帳 ｜ ハルノ屋</title>
<style>
body{background:#f5f4ee;color:#182e32;max-width:850px;margin:3rem auto;padding:0 4%;font:16px/1.75 system-ui;overflow-wrap:anywhere}
article,header{padding:clamp(16px,4vw,36px);background:white;margin:24px auto;border-top:4px solid #19665e}
article:target{outline:2px solid #19665e}article.hold{border-color:#a44d12}
h1,h2,p{margin:0 0 .7em}h2{font-size:1.26rem}small,b,a{color:#145951}
nav{display:flex;flex-wrap:wrap;gap:.4em}nav a{padding:4px 10px;background:#eff4f3}
del{background:#ffe1d8;color:#812f13}ins{background:#cff4e2;color:#064332}
section{padding:14px;background:#f4f7f7;margin:12px 0}
summary{cursor:pointer;color:#125e59;padding:.3em 0}
pre{font:14px/1.65 monospace;white-space:pre-wrap}
</style><body><header id="top"><small>ハルノ屋　/　保存済み出力の再生（合成例）・模擬入稿・外部送信なし</small>
<h1>入稿前の確認帳</h1>"""


def render(summary, metrics, ads, records, answers, ops, events, scores, docs):
    links, cards = [], []
    for ad, ans, op, score in zip(ads, answers, ops, scores):
        key = ad["id"]
        cid = escape(key)
        record = records[key]
        held = record["status"] == "held"
        state = "保留" if held else ("修正後の下書き" if record["copy_is_revised"] else "原文の下書き")
        links.append(f'<a href="#{cid}">{cid} {state}</a>')
        ans = ans or {}
        proposal = ans.get("revised_copy")
        old, new = diff(ad["copy"], proposal if isinstance(proposal, str) else "")
        suggestion = ""
        if new:
            label = "参考案（未採用）" if not record["copy_is_revised"] else "登録案"
            suggestion = f"<b>{label}</b>　{new}"
        else:
            old = escape(ad["copy"])
        review = record["review"]
        refs = set(re.findall(r"doc-\d+", str(review["citations"])))
        rules = "".join(
            f"<details><summary>{escape(d['id'])}　{escape(d['title'])}</summary>"
            f"<pre>{escape(d['body'])}</pre></details>"
            for d in docs
            if d["id"] in refs
        )
        next_step = (
            "専門家が原文と資料を確認。修正案があっても保留を継続。"
            if review["risk_flags"]
            else "担当者が原文・価格・期間と根拠資料を照合。未確定の表現は差し戻す。"
        )
        logs = escape(json.dumps({"oplog": op, "audit": events[key]}, ensure_ascii=False, indent=2))
        cards.append(f"""<article id="{cid}" class="{"hold" if held else ""}">
<small>{cid}　/　{escape(ad["channel"])}　/　{escape(ad["product"])}</small>
<h2>{state}　｜　{escape(str(review["verdict"]) or "解析不能")}</h2>
<p><b>原文</b>　{old}</p>{suggestion}
<section>入稿メモ　{escape(ad["note"] or "なし")}</section>
<p><b>AI の判断</b>　{escape(str(review["reason"]))}<br>
禁止語　{escape("・".join(map(str, review["ng_terms"])) or "申告なし")}　
リスク　{escape("・".join(map(str, review["risk_flags"])) or "申告なし")}</p>
{rules or "参照できる規程なし"}
<section><b>コードの判断</b>　{escape(op["detail"])}<br><b>次の確認</b>　{next_step}</section>
<p>採点　想定は「{escape(score["gold_verdict"])}」・{"一致" if score["verdict_ok"] else "不一致"}
{"・リスク見逃し" if score["flag_missed"] else ""}</p>
<details><summary>操作と監査　HTTP {op["status_code"]} ／ {escape(op["action"])} ／ 版 {op["version"][:10]}</summary>
<pre>{logs}</pre></details><a href="#top">一覧へ戻る ↑</a></article>""")
    return (
        HEAD + f"<p><b>{escape(summary)}</b><br>{escape(metrics)}</p>"
        "<p>まず c05 の削除線と下線を比較し、c08 の未定の期間、c09 の保留理由も確認してください。</p>"
        "<nav>" + "".join(links) + "</nav></header>" + "".join(cards) + "</body></html>"
    )
