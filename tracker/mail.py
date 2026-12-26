"""提醒层：用 Gmail 发邮件。密码只从环境变量读，不写进任何文件。"""
import os, re, smtplib, ssl
from email.message import EmailMessage
from html import escape

LINE = "font-family:Arial,'PingFang SC',sans-serif;font-size:14px;line-height:1.6;color:#222"
LINK, A = re.compile(r"(https?://[^<\s]+)"), r"<a href='\1'>\1</a>"
TYPE = {"intern": "实习", "fulltime": "全职", "page": "项目页"}


def send(subject, html, plain):
    u, p, to = (os.environ.get(k, "").strip() for k in ("MAIL_USER", "MAIL_APP_PASSWORD", "MAIL_TO"))
    host, port = os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", "465"))
    if not u or (not p and host == "smtp.gmail.com"):
        raise RuntimeError("还没有设置 MAIL_USER 和 MAIL_APP_PASSWORD")
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, f"岗位提醒 <{u}>", to or u
    m.set_content(plain)
    m.add_alternative(f'<div style="{LINE}">{html}</div>', subtype="html")
    if host == "smtp.gmail.com":
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=40) as s:
            s.login(u, p.replace(" ", ""))
            s.send_message(m)
    else:  # 本地测试用
        with smtplib.SMTP(host, port, timeout=20) as s:
            s.send_message(m)


def facts(r):
    f = [TYPE[r["type"]] + (f"（{r['season']}）" if r["season"] else ""), "香港" if r["place"] == "香港" else (r["location"] or r["place"])[:24]]
    if r.get("dirs"):
        f.append("方向：" + "、".join(r["dirs"][:2]))
    if r["grad"]:
        f.append(r["grad"])
    if r["deadline"]:
        f.append(f"{r['deadline']} 截止")
    if r["visa"]:
        f.append(f"签证：{r['visa']}")
    return f


def block(company, rows, limit):
    h = [f"<p style='margin:14px 0 2px'><b>{escape(company)}</b></p>"]
    t = [company]
    for r in rows[:limit]:
        f = "；".join(x for x in facts(r) if x)
        h.append(f"<div style='margin:0 0 6px'><a href='{escape(r['url'], quote=True)}'>{escape(r['title'])}</a><br><span style='color:#666'>{escape(f)}</span></div>")
        t += [f"  {r['title']}", f"  {f}", f"  {r['url']}"]
    if len(rows) > limit:
        h.append(f"<div style='color:#666'>还有{len(rows) - limit}个</div>")
        t.append(f"  还有{len(rows) - limit}个")
    return "".join(h), "\n".join(t)


def prog(ps):
    """项目层的条目：公司、时间、依据"""
    from .program import when
    out = []
    for p in ps:
        say = [when(p), "" if p["evidence"] == "初始记录" else p["evidence"], p.get("last") if p["state"] != "open" else "", p.get("grad"), p.get("note"), p.get("visa") and "签证：" + p["visa"],
               p["state"] in ("wait", "check", "ask", "unknown") and p.get("auto") != "官网" and re.search("[\u4e00-\u9fff]", p["company"]) and "官网抓不到，也可以在微信搜“" + re.sub(r"[（(].*|\s.*", "", p["company"]) + " 招聘”"]
        out.append((p["company"], p["url"], "；".join(x for x in say if x)))
    return out


def render(sections, limit=6):
    """sections: [(小标题, {公司: [岗位]} 或 [文字])]"""
    H, T = [], []
    for title, body in sections:
        if not body:
            continue
        H.append(f"<p style='margin:20px 0 4px;border-bottom:1px solid #ddd'>{escape(title)}</p>" if title else "<br>")
        T += ["", title]
        if isinstance(body, dict):
            for c, rows in body.items():
                h, t = block(c, rows, limit)
                H.append(h)
                T.append(t)
        elif isinstance(body[0], tuple):
            for c, u, say in body:
                name = f"<a href='{escape(u, quote=True)}'>{escape(c)}</a>" if u else escape(c)
                H.append(f"<div style='margin:6px 0'><b>{name}</b><br><span style='color:#666'>{escape(say)}</span></div>")
                T += [c, f"  {say}", f"  {u}"]
        else:
            H += [f"<div>{LINK.sub(A, escape(x))}</div>" for x in body]
            T += body
    return "".join(H), "\n".join(T).strip()
