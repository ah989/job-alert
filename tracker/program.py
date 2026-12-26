"""第一层：每家公司的暑期实习项目、全职项目开了没有。

data/programs.json 里每家公司每条线一条记录，state 取值：
open 开着 / check 有项目但要核对 / wait 还没开 / ask 没有公开项目，可主动问 / closed 已截止 / unknown 不清楚
"""
import csv, datetime as dt, io, re
from . import judge as J

THIRD = re.compile("linkedin|workopia|jobsdb|jobleads|whatjobs|indeed|ctgoodjobs|efinancialcareers|iguopin|shixiseng")
LABEL = {"open": "开着", "check": "可能开着，去核对", "wait": "还没开", "ask": "没见过暑期项目，可主动问", "closed": "已截止", "unknown": "不清楚"}
KIND = {"summer": "暑期实习", "fulltime": "全职"}


def sync(progs, seeds, companies):
    """把 config/programs.json 里的初始状态放进来。程序自己检测到的状态优先，不会被覆盖。"""
    info = {c["name"]: c for c in companies}
    for n, s in seeds.items():
        c = info.get(n, {})
        auto = "官网" if any(x["type"] != "page" for x in c.get("sources", [])) else "项目页" if c.get("sources") else "汇总清单" if c else "不检测"
        p = progs.get(f"{n}|summer")
        if p and p["evidence"] == "初始记录" and not p["last_seen"]:  # 程序还没自己检测到过，用最新的初始记录
            p.update(state=s["state"], deadline=s["deadline"], url=s["url"])
        p = progs.setdefault(f"{n}|summer", dict(company=n, type="summer", round="2027", state=s["state"], opened="", deadline=s["deadline"], url=s["url"], evidence="初始记录", count=0, last_seen="", official=False, alerted="", reminded=""))
        p.update(auto=auto, est=s.get("est", 0), star=c.get("star", False), expect=s["expect"], last=s["last"], window=s["window"], note=s["note"], category=c.get("cat", ""))


def mark(progs, co, kind, rnd, evidence, url, today, key, official, quiet, deadline="", grad="", visa="", guess=False):
    """记录一次“项目开了”的证据。返回需要提醒的记录，没有新情况返回 None。"""
    k = f"{co['name']}|{kind}"
    p = progs.get(k)
    if p is None:
        p = progs[k] = dict(company=co["name"], type=kind, round="", state="unknown", opened="", deadline="", url=url, evidence="", count=0, last_seen="", official=False, alerted="", reminded="", auto="官网" if official else "汇总清单", star=co["star"], expect="", last="", window="", note="", category=co["cat"])
    if p["round"] and rnd < p["round"]:
        return None  # 上一届的岗位，不影响当前状态
    fresh = p["state"] != "open" or rnd > p["round"] or not p["opened"]
    was_open = p["state"] == "open" and rnd == p["round"]
    if rnd > p["round"]:
        p.update(count=0, alerted="", deadline="")
    p.update(state="open", round=rnd, last_seen=today)
    p["count"] += 1
    if official or not p["official"]:
        if fresh or (official and not p["official"]):
            # 汇总清单里的第三方链接，不覆盖已有的官网链接
            keep = p["url"] and not official and THIRD.search(url) and not THIRD.search(p["url"])
            p.update(evidence=("疑似：" if guess else "") + evidence[:120], url=p["url"] if keep else url or p["url"], official=official, source=key)
    if deadline and (not p["deadline"] or deadline > p["deadline"]):
        p["deadline"] = deadline
    p["grad"], p["visa"] = p.get("grad") or grad, p.get("visa") or visa
    if fresh:
        p["opened"] = today
        # 第一次扫描就在的、或初始记录里已经知道开着的，不当作“刚开”（quiet）
        if quiet or was_open:
            p["alerted"] = p["alerted"] or "baseline"
        elif not p["alerted"]:
            return p
    return None


def page(progs, co, added, url, today, key):
    """项目页有新内容。明确写着开放就算开了，否则只提醒去看。"""
    t = " ".join(added)
    if J.OPEN_PAGE.search(t) and not J.CLOSED_PAGE.search(t):
        return mark(progs, co, "summer", "2027", "项目页写着：" + "；".join(added), url, today, key, True, False, J.deadline(t))
    return None


def refresh(progs, today, healthy):
    """截止日过了、或官网上连续几天看不到了，就改成已截止。"""
    d = dt.date.fromisoformat(today)
    for p in progs.values():
        if p["state"] != "open":
            continue
        if p["deadline"] and p["deadline"] < today:
            p.update(state="closed", evidence=f"{p['deadline']} 已截止")
        elif not p["last_seen"] and not p["deadline"] and today > "2027-01-25":
            p.update(state="check", evidence="12月时开着，之后没再检测到，请核对")
        elif p["last_seen"] and p.get("source") in healthy and (d - dt.date.fromisoformat(p["last_seen"])).days >= 5 and not p.get("source", "").startswith("page"):
            p.update(state="closed", evidence=f"{p['last_seen']} 之后官网不再列出")


def due(progs, today, limit=15):
    """快到上一轮的开放时间、但还没检测到的。每家提醒一次。"""
    d, out = dt.date.fromisoformat(today), []
    for p in progs.values():
        if p["type"] == "summer" and p["state"] in ("wait", "check", "ask", "unknown") and p["expect"] and not p["reminded"]:
            n = (dt.date.fromisoformat(p["expect"]) - d).days
            if -30 <= n <= 7:
                out.append((not p["star"], bool(p.get("est")), n, p))
    return [p for *_, p in sorted(out, key=lambda x: x[:3])[:limit]]


def when(p):
    if p["deadline"] and p["state"] != "wait":
        return f"{p['deadline']} 截止"
    if p["state"] in ("wait", "check", "ask", "unknown"):
        return p["expect"] and f"{'建议' if p.get('est') else '预计'} {p['expect'][5:]} 前后{'看一眼' if p.get('est') else ''}" or (f"预计 {p['window']}" if p["window"] else "")
    return ""


ORDER = ["open", "check", "wait", "ask", "unknown", "closed"]


def rows(progs, kind):
    r = [p for p in progs.values() if p["type"] == kind]
    return sorted(r, key=lambda p: (ORDER.index(p["state"]), not p["star"], p["deadline"] or p["expect"] or "9999", p["company"]))


def status_md(progs, today):
    """给人看的看板，直接在 GitHub 上打开。"""
    cell = lambda x: str(x or "").replace("|", "/").replace("\n", " ")
    out = [f"# 项目状态看板", "", f"更新：{today}（UTC）。★是重点公司。"]
    for kind in ("summer", "fulltime"):
        rs = rows(progs, kind)
        out += ["", f"## {KIND[kind]}", "", "、".join(f"{LABEL[s]}{n}家" for s in ORDER if (n := sum(p["state"] == s for p in rs)))]
        for s in ORDER:
            g = [p for p in rs if p["state"] == s]
            if g:
                out += ["", f"### {LABEL[s]}", "", "| 公司 | 时间 | 说明 | 怎么查 |", "|---|---|---|---|"]
                for p in g:
                    say = "；".join(x for x in (p["evidence"] if p["evidence"] != "初始记录" else "", p["last"], p["note"], p.get("grad"), p.get("visa")) if x)
                    out.append(f"| {'★ ' if p['star'] else ''}{'[' + cell(p['company']) + '](' + p['url'] + ')' if p['url'] else cell(p['company'])} | {cell(when(p))} | {cell(say)[:160]} | {p['auto']} |")
    return "\n".join(out) + "\n"


def status_csv(progs):
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(["公司", "项目", "届别", "状态", "首次发现", "截止日", "预计开放", "重点", "说明", "链接", "怎么查"])
    for k in ("summer", "fulltime"):
        for p in rows(progs, k):
            w.writerow([p["company"], KIND[k], p["round"], LABEL[p["state"]], p["opened"], p["deadline"], p["expect"] or p["window"], "是" if p["star"] else "", p["evidence"], p["url"], p["auto"]])
    return f.getvalue()
