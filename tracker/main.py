"""主流程：抓取 -> 和上次对比 -> 判断 -> 存进岗位库 -> 发邮件。

python -m tracker.main            正常跑一轮
python -m tracker.main --all      不管时间间隔，所有来源都查一遍
python -m tracker.main --check    只测试每个来源能不能抓到，不存档、不发邮件
python -m tracker.main --testmail 发一封测试邮件
"""
import argparse, collections, concurrent.futures as cf, datetime as dt, hashlib, itertools, json, os, re, sys, traceback
from pathlib import Path
from urllib.parse import urlsplit
from . import judge as J, mail, news as N, program as G, sources as S

ROOT = Path(os.environ.get("JT_ROOT") or Path(__file__).resolve().parent.parent)
JOBS, STATE, REJ = ROOT / "data/jobs.json", ROOT / "data/state.json", ROOT / "data/rejected.json"
PROG = ROOT / "data/programs.json"
RELAY = ROOT / "relay.json"  # Mac 抓好送来的结果，见 relay.py
FIT = {"高": 0, "中": 1, "冲刺": 1, "低": 2}
REPOST_DAYS = 45  # 同名岗位消失这么久又出现，当作新岗位


def load(p, d):
    return json.loads(p.read_text("utf-8")) if p.exists() else d


def save(p, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(x, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(p)


def norm(t):
    return re.sub(r"[\W_]+", "", re.sub(r"[(（]\s*[A-Za-z]{0,3}\d{3,}\s*[)）]", "", t)).lower()


def src_key(s):
    return s["type"] + ":" + "/".join(str(s[k]) for k in sorted(s) if k != "type")


def fetch(s):
    f = N.SITES[s["type"]][0] if s["type"] in N.SITES else S.FEEDS[s["type"]][0] if s["type"] in S.FEEDS else lambda: S.ADAPTERS[s["type"]](s)
    return f()


def run_group(tasks):
    """同一个网站的来源排队抓，不同网站并行，避免给对方太大压力。"""
    out, limited = [], 0
    for key, s, cos in sorted(tasks, key=lambda x: not any(c["star"] for c in x[2] or [])):  # 重点公司先抓
        if limited >= 3:
            out.append((key, s, cos, [], "同一网站连续3次说太频繁，这一轮先不抓了"))
            continue
        try:
            out.append((key, s, cos, fetch(s), None))
            limited = 0
        except S.NoneNow as e:
            out.append((key, s, cos, [], e))
            limited = 0
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", "")
            limited = limited + 1 if code == 429 and e.response.headers.get("Retry-After") else 0
            out.append((key, s, cos, [], f"{type(e).__name__} {code} {str(e)[:120]}".strip()))
    return out


def plan(companies, st, now, P, everything, relay={}):
    """决定这一轮查哪些来源。重点公司每轮都查，其余隔几小时查一次。Mac 送来新结果的马上用；Mac 刚送过的不再去打扰网站。"""
    by = {}
    for c in companies:
        for s in c["sources"]:
            by.setdefault(src_key(s), (s, []))[1].append(c)
    due = []
    for k, (s, cos) in by.items():
        gap = P["star_every_minutes"] if any(c["star"] for c in cos) else P["other_every_hours"] * 60
        due.append((k, s, cos, gap))
    for n, (_, h) in S.FEEDS.items():
        due.append((n, {"type": n}, None, h * 60))
    for n in N.SITES:
        due.append((n, {"type": n}, None, N.HOURS * 60))
    out = []
    for k, s, cos, gap in due:
        at = relay.get(k, {}).get("at", "")
        if at and (now - dt.datetime.fromisoformat(at)).total_seconds() < (gap + 120) * 60:
            if everything or at > st["sources"].get(k, {}).get("relay", ""):
                out.append((k, s, cos))
            continue
        relay.pop(k, None)  # 太旧，Mac 可能关机了，改回直接抓
        last = st["sources"].get(k, {}).get("last_try")
        if everything or not last or st["sources"][k].get("busy") or (now - dt.datetime.fromisoformat(last)).total_seconds() >= gap * 60 - 300:
            out.append((k, s, cos))
    return out


def fetch_all(tasks):
    g = collections.defaultdict(list)
    for t in tasks:
        s = t[1]
        site = s.get("url") or s.get("base")  # 网页和自带域名的来源按网站分组，不同网站可以同时抓
        # Moka 和 Workday 各家公司背后是同一套服务器，限流一起算，所以各排一队
        g[s.get("host") if s["type"] not in ("moka", "workday") and s.get("host") else urlsplit(site).netloc if site else s["type"]].append(t)
    with cf.ThreadPoolExecutor(16) as ex:
        for r in ex.map(run_group, g.values()):
            yield from r


def from_relay(tasks, relay):
    for k, s, cos in tasks:
        r = relay[k]
        yield k, s, cos, r["rows"], S.NoneNow(r["none"]) if r.get("none") else None


def absorb(raw, co, key, first, jobs, rej, progs, now, P):
    """把抓到的岗位并入岗位库。返回 (新岗位, 新开的项目, 每家公司这次新增了多少学生岗)。"""
    today, new, opened, burst = now.date().isoformat(), [], [], collections.Counter()
    official = key not in S.FEEDS
    for j in raw:
        if not J.is_student(j):
            continue
        c = co(j) if callable(co) else co
        if not c:
            continue
        rid = hashlib.sha1(f"{c['name']}|{norm(j['title'])}|{j['id'] if j['kind'] == 'page' else ''}".encode()).hexdigest()[:12]
        old = jobs.get(rid)
        if old and (now.date() - dt.date.fromisoformat(old["last_seen"])).days <= REPOST_DAYS:
            old["last_seen"] = today
            if old.get("program"):
                touch(progs, c, old["program"], today)
            if official and not old["official"]:
                old.update(url=j["url"], official=True, source=key)
            old["deadline"] = old["deadline"] or j["deadline"]
            continue
        x = rej.get(rid)
        if not old and x and (now.date() - dt.date.fromisoformat(x["seen"])).days <= REPOST_DAYS:
            x["seen"] = today
            if x.get("program"):
                touch(progs, c, x["program"], today)
            continue
        v = J.judge(j, c, P, now.month)
        # 只有值得看的岗位才去读详情页，读完再判断一次
        if v["level"] != "store" and j.get("detail"):
            try:
                S.detail(j)
                v = J.judge(j, c, P, now.month)
            except Exception:
                pass
        dl = j["deadline"] or J.deadline(j.get("jd") or "")
        if v["program"]:
            # 全职只有2028届、或JD明确收你的毕业时间，才单独提醒“开了”
            quiet = first or (v["program"][0] == "fulltime" and int(v["program"][1]) < P["fulltime_cohort"] and v["grad_ok"] != "ok")
            p = G.mark(progs, c, *v["program"], j["title"], j["url"], today, key, official, quiet, dl, v["grad"], v["visa"])
            if p:
                opened.append(p)
        if v["counted"]:
            burst[(c["name"], v["type"])] += 1
        if v["level"] == "store":
            rej[rid] = dict(program=v["program"], company=c["name"], title=j["title"][:80], why=v["why"], url=j["url"], seen=today, first_seen=today)
            continue
        r = dict(id=rid, company=c["name"], title=j["title"], type=v["type"], season=v["season"], location=j["loc"][:80], place=v["place"], grad=v["grad"], grad_ok=v["grad_ok"],
                 deadline=dl, visa=v["visa"], fit=v["fit"], dirs=v["dirs"], program=v["program"], star=c["star"], category=c["cat"], level=v["level"], why=v["why"], url=j["url"],
                 official=key not in S.FEEDS, source=key, posted=j["posted"], first_seen=today, last_seen=today, baseline=first, mailed="", status="new")
        if os.environ.get("SAVE_JD") == "1":
            r["jd"] = (j.get("jd") or "")[:8000]
        jobs[rid] = r
        new.append(r)
    return new, opened, burst


def touch(progs, c, prog, today):
    p = progs.get(f"{c['name']}|{prog[0]}")
    if p and p["round"] == str(prog[1]):
        p["last_seen"] = today


def bursts(v, burst, cos, progs, key, now, P):
    """一次冒出一大批岗位，通常就是项目统一开放。和这个来源平时的数量比，避免大厂天天发岗误报。"""
    out = []
    avg, n = v.get("avg", 0), v.get("checks", 0)
    total = sum(burst.values())
    v["avg"], v["checks"] = round((avg * min(n, 20) + total) / (min(n, 20) + 1), 2), n + 1
    if n < 5:
        return out
    for (name, typ), k in burst.items():
        if k >= max(P["burst_min"], 4 * avg):
            kind, c = ("summer", "2027") if typ == "intern" else ("fulltime", str(P["fulltime_cohort"])), next(x for x in cos if x["name"] == name)
            p = progs.get(f"{name}|{kind[0]}")
            if p and p["state"] == "open" and p["round"] >= kind[1]:
                continue
            m = G.mark(progs, c, *kind, f"一次新增{k}个{mail.TYPE[typ]}岗位，点进去确认", (p or {}).get("url") or "", now.date().isoformat(), key, True, False, guess=True)
            if m:
                out.append(m)
    return out


def group(rows):
    rows = sorted(rows, key=lambda r: (not r["star"], FIT[r["fit"]], r["deadline"] or "9999"))
    g = collections.OrderedDict()
    for r in rows:
        g.setdefault(r["company"], []).append(r)
    return g


def board():
    r = os.environ.get("GITHUB_REPOSITORY")
    return [f"全部公司的状态：https://github.com/{r}/blob/data/data/STATUS.md"] if r else []


def instant(jobs, progs, pages, notices, stamp):
    """有事才发。第一层（项目开了）放最前面，第二层（相关岗位）放后面。"""
    pr = [p for p in progs.values() if p["state"] == "open" and p["opened"] and not p["alerted"]]
    pr.sort(key=lambda p: (p["type"] != "summer", not p["star"]))
    rows = [r for r in jobs.values() if r["level"] == "now" and not r["mailed"] and not r["baseline"]]
    pages = [x for x in pages if x["star"]]
    hot = [x for x in notices if x["now"]]
    if not pr and not rows and not pages and not hot:
        return 0
    s, f = [p for p in pr if p["type"] == "summer"], [p for p in pr if p["type"] == "fulltime"]
    head = lambda t, x: f"{t}：{'、'.join(p['company'] for p in x[:4])}{f'等{len(x)}家' if len(x) > 4 else ''}"
    g = group(rows)
    subject = "；".join([head("暑期实习开了", s)] * bool(s) + [head("全职开了", f)] * bool(f)) or (f"项目页有更新：{pages[0]['company']}" if pages else f"相关岗位{len(rows)}个：{'、'.join(list(g)[:4])}" if rows else f"公众号有新公告：{'、'.join(hot[0]['companies'][:3])}")
    sec = [("暑期实习项目开了", mail.prog(s)), ("全职项目开了", mail.prog(f)), ("项目页有新内容，去看看", mail.prog(pages)), ("公众号和高校就业网的新公告", [N.line(x) for x in hot]), ("和你方向相关的新岗位", g), ("", board())]
    mail.send(subject, *mail.render(sec, 8))
    for p in pr:
        p["alerted"] = stamp
    for r in rows:
        r["mailed"] = stamp
    return len(pr) + len(rows) + len(pages) + len(hot)


def digest(jobs, rej, progs, pages, notices, st, now, P):
    stamp, today = now.isoformat(timespec="minutes"), now.date()
    first = not st["last_digest"]
    fresh = [r for r in jobs.values() if not r["mailed"]]
    now_rows, maybe = [r for r in fresh if r["level"] == "now"], [r for r in fresh if r["level"] == "digest"]
    left = lambda d: (dt.date.fromisoformat(d) - today).days if d else 999
    opens = [p for p in G.rows(progs, "summer") if p["state"] == "open"]
    soon = [p for p in opens if 0 <= left(p["deadline"]) <= 7]
    due = G.due(progs, today.isoformat())
    m = group(maybe)
    more = len(m) - P["digest_max_companies"]
    m = dict(list(m.items())[:P["digest_max_companies"]])
    bad = sorted((k, v) for k, v in st["sources"].items() if v.get("fails", 0) >= 3)
    slow = list(dict.fromkeys(n for k, v in bad if v["error"].startswith("对方限流") for n in v.get("companies", [])))
    bad = [x for x in bad if not x[1]["error"].startswith("对方限流")]
    busy = sum(1 for v in st["sources"].values() if v.get("busy") and not v.get("fails"))
    health = [f"来源正常{sum(1 for v in st['sources'].values() if not v.get('fails') and not v.get('busy'))}个，连续失败{len(bad)}个" + (f"，被限流{busy}个（下一轮会再试）" if busy else "") + "。"] + [f"{'、'.join(v.get('companies', [])[:3]) or k}：{v['error']}" for k, v in bad[:25]]
    if slow:
        health.insert(1, f"超过一天没查到（对方限流）{len(slow)}家：{'、'.join(slow[:40])}。")
    if st.get("mac_seen") and now - dt.datetime.fromisoformat(st["mac_seen"]) > dt.timedelta(days=1):
        health.insert(0, f"Mac 补抓从{st['mac_seen'][5:16].replace('T', ' ')}（UTC）起没送来结果。Mac 如果一直开着，就是出了问题，请查一下。")
    why = collections.Counter(re.split("[：，]", x["why"])[0][:14] for x in rej.values() if x["first_seen"] == today.isoformat())
    if why:
        health.append(f"今天排除了{sum(why.values())}个岗位：" + "，".join(f"{k}{n}个" for k, n in why.most_common(6)) + "。明细在 data/rejected.json。")
    if more > 0:
        health.insert(0, f"另有{more}家公司的岗位没列出，见 data/jobs.json。")
    sec = [("7天内截止的暑期项目", mail.prog(soon)),
           ("现在开着的暑期项目", mail.prog([p for p in opens if p not in soon]) if first or today.weekday() == 0 else []),
           ("快到上一轮的开放时间了，还没检测到，点开看一眼", mail.prog(due)),
           ("项目页有更新", mail.prog([x for x in pages if not x["star"]])),
           ("公众号和高校就业网的新公告", [N.line(x) for x in sorted((x for x in notices if not x["hot"]), key=lambda x: (not x["star"], not x["companies"], x["date"]))[:20]]),
           ("和你方向相关的岗位（第一次扫描时就在）", group(now_rows)), ("拿不准的岗位，扫一眼", m), ("抓取情况", health), ("", board())]
    mail.send(f"每日汇总 {today.month}月{today.day}日：暑期项目开着{len(opens)}家，快截止{len(soon)}家，待确认岗位{len(maybe)}个", *mail.render(sec, 4))
    for r in fresh:
        r["mailed"] = stamp
    for p in due:
        p["reminded"] = stamp
    st["last_digest"] = today.isoformat()
    return len(fresh)


def main(argv=None):
    a = argparse.ArgumentParser()
    for x in ("all", "check", "testmail", "digest"):
        a.add_argument("--" + x, action="store_true")
    a = a.parse_args(argv)
    if a.testmail:
        mail.send("岗位提醒：测试成功", "<p>收到这封就说明邮件设置好了。</p>", "收到这封就说明邮件设置好了。")
        print("测试邮件已发出")
        return 0
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    P, companies = load(ROOT / "config/profile.json", {}), load(ROOT / "config/companies.json", [])
    st, jobs, rej, progs = load(STATE, {"sources": {}, "last_digest": "", "pages": []}), load(JOBS, {}), load(REJ, {}), load(PROG, {})
    if st.get("v") != 2:  # 第一版的旧数据没有项目信息，重新开始
        st, jobs, rej, progs = {"v": 2, "sources": {}, "last_digest": "", "pages": []}, {}, {}, {}
    if st.get("rules", 1) < 2:  # 2027年1月起，“Intern 2027”也算暑期项目：以前因此没提醒的，重新判断一次
        off = {c["name"] for c in companies if c.get("offcycle")}
        for k in [k for k, x in rej.items() if "地点不在" not in x["why"] and (J.named_year(x["title"], P["summer_year"]) or x["company"] in off and re.search(rf"{P['summer_year']}.*off.?cycle", x["title"], re.I))]:
            del rej[k]
        st["rules"] = 2
    G.sync(progs, load(ROOT / "config/programs.json", {}), companies)
    pages = st.setdefault("pages", [])
    alias = {}
    for c in companies:
        for n in c["feed"]:
            alias.setdefault(n.lower(), c)
    find = N.matcher(companies)
    relay = load(RELAY, {})
    seen = max((v["at"] for v in relay.values()), default="")
    if seen:
        st["mac_seen"] = seen
    tasks = plan(companies, st, now, P, a.all or a.check, relay)
    mine, rest = [t for t in tasks if t[0] in relay], [t for t in tasks if t[0] not in relay]
    print(f"这一轮查{len(tasks)}个来源" + (f"，其中{len(mine)}个用Mac送来的结果（{seen[5:16].replace('T', ' ')} UTC）" if mine else ""))
    new, good, healthy = [], 0, set()
    for key, s, cos, raw, err in itertools.chain(from_relay(mine, relay), fetch_all(rest)):
        v = st["sources"].setdefault(key, {"fails": 0, "ready": False})
        v["last_try"] = now.isoformat(timespec="seconds")
        if key in relay:
            v["relay"] = relay[key]["at"]
        if not (isinstance(err, str) and " 429 " in err):
            v.pop("busy", None)
        v["companies"] = [c["name"] for c in cos or []]
        none = isinstance(err, S.NoneNow)  # 确认过接口正常，只是现在没有学生岗位
        if none:
            good += 1
            healthy.add(key)
            v.update(fails=0, error="", count=0, last_ok=now.isoformat(timespec="seconds"))
        elif isinstance(err, str) and " 429 " in err:
            # 被限流不是接口坏了：下一轮就再试，超过一天都没成功才算失败
            v.setdefault("busy", now.isoformat(timespec="seconds"))
            late = now - dt.datetime.fromisoformat(v["busy"]) > dt.timedelta(days=1)
            v["fails"], v["error"] = v.get("fails", 0) + 1 if late else 0, "对方限流，一直没轮到" if late else ""
        elif err or not raw:
            # 没确认过的空列表算异常：多半是接口变了
            v["fails"], v["error"] = v.get("fails", 0) + 1, err or "返回0个岗位"
        else:
            good += 1
            healthy.add(key)
            v.update(fails=0, error="", count=len(raw), last_ok=now.isoformat(timespec="seconds"))
        if a.check:
            print(f"{'成功' if raw else '暂无' if none else '限流' if v.get('busy') else '失败'}\t{key[:70]}\t{len(raw)}\t{'、'.join(v['companies'][:2])}\t{err or ''}")
            continue
        if raw and key in N.SITES:
            st.setdefault("notices", []).extend(N.absorb(key, raw, st, find, progs, now))
            continue
        if raw and s["type"] == "page":
            lines, old = raw[0].pop("lines"), v.get("lines")
            added = [x for x in lines if old is not None and x not in old]
            v["lines"] = lines
            v["ready"] = True
            if not added:
                continue  # 第一次看到，或只是删了内容，不提醒
            if not G.page(progs, cos[0], added, s["url"], now.date().isoformat(), key):
                pages.append(dict(company=cos[0]["name"], star=cos[0]["star"], type="summer", state="check", deadline="", expect="", window="", evidence="；".join(added)[:200], url=s["url"]))
            continue
        if none and cos:
            bursts(v, collections.Counter(), cos, progs, key, now, P)
            v["ready"] = True  # 之后再出现的岗位就是新开的，要提醒
        if raw:
            co = (lambda j: alias.get((j.get("company") or "").lower())) if cos is None else cos[0]
            n, _, b = absorb(raw, co, key, not v["ready"], jobs, rej, progs, now, P)
            new += n
            if v["ready"] and cos:
                bursts(v, b, cos, progs, key, now, P)
            v["ready"] = True
    print(f"成功{good}个，值得看的新岗位{len(new)}个，其中马上提醒{sum(r['level'] == 'now' and not r['baseline'] for r in new)}个")
    if a.check:
        return 0
    G.refresh(progs, now.date().isoformat(), healthy)
    keep = lambda: (save(JOBS, jobs), save(REJ, rej), save(PROG, progs), save(STATE, st), (ROOT / "data/STATUS.md").write_text(G.status_md(progs, now.isoformat(" ", "minutes")), "utf-8"), (ROOT / "data/programs.csv").write_text(G.status_csv(progs), "utf-8-sig"))
    keep()
    code = 0
    try:
        notices = st.setdefault("notices", [])
        n = instant(jobs, progs, pages, notices, now.isoformat(timespec="minutes"))
        pages[:] = [x for x in pages if not x["star"]]
        notices[:] = [x for x in notices if not x["now"]]
        d = 0
        if a.digest or not st["last_digest"] or (now.hour >= P["digest_hour_utc"] and st["last_digest"] != now.date().isoformat()):
            d = digest(jobs, rej, progs, pages, notices, st, now, P)
            pages.clear()
            notices.clear()
        print(f"即时提醒{n}条，汇总邮件{d}个岗位")
    except Exception:
        traceback.print_exc()
        print("邮件没发出去。岗位已经存好，下一轮会重发。")
        code = 1
    keep()
    return code


if __name__ == "__main__":
    sys.exit(main())
