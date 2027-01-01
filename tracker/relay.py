"""在自己的Mac上跑：GitHub的服务器常被Workday限流，这些公司改由Mac抓，结果放到仓库的 mac 分支，GitHub那边合并。

python -m tracker.relay            到时间的才抓（装好后由系统每30分钟运行一次）
python -m tracker.relay --all      全部抓一遍
python -m tracker.relay --dry      只抓不上传

不读邮箱密码，也不发邮件。只上传岗位名、地点、链接，和JD里关于毕业时间、暑期、签证、截止日的句子。
"""
import argparse, concurrent.futures as cf, datetime as dt, itertools, json, os, re, subprocess
from . import judge as J, main as M, sources as S

TYPES = {"workday"}
HOSTS = ("jobs.aiib.org",)  # GitHub 连不上、自己的电脑能连的网站
HOME = M.ROOT / "mac"  # 本机记录，不上传
CACHE_DAYS = 3
GRAD = re.compile(r"graduat|class of|completion of (?:your|their)|expected to complete|毕业|畢業|届|deadline|clos(?:e|es|ing)|apply by|截止|截至", re.I)
KEEP = (GRAD, J.VISA, J.SUMMER, J.CONVERT, J.OFF_JD, J.PROG_JD)


def mine(s):
    return s["type"] in TYPES or any(h in (s.get("base") or s.get("url") or "") for h in HOSTS)


def excerpt(jd):
    """JD只留判断要用的句子，不把全文放到公开仓库。"""
    spans = sorted((max(0, m.start() - 60), m.end() + 170) for rx in KEEP for m in rx.finditer(jd))
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(b, out[-1][1])
        else:
            out.append([a, b])
    return " … ".join(jd[a:b] for a, b in out)[:6000]


def enrich(raw, co, P, now, cache):
    """值得看的岗位读详情页。读过的几天内不重复读。"""
    rows = []
    for j in raw:
        d = j.get("detail")
        if d and J.is_student(j) and J.judge(j, co, P, now.month)["level"] != "store":
            c = cache.get(d)
            if not c or (now.date() - dt.date.fromisoformat(c["at"])).days >= CACHE_DAYS:
                try:
                    S.detail(j)
                    c = cache[d] = dict(at=now.date().isoformat(), jd=excerpt(j["jd"]), loc=j["loc"], posted=j["posted"], deadline=j["deadline"] or J.deadline(j["jd"]))
                except Exception:
                    c = None  # 这次没读到，留着 detail，GitHub那边会再试
            if c:
                j = {k: v for k, v in {**j, **c}.items() if k not in ("detail", "at")}
        rows.append(j)
    return rows


def git(*a, data=None):
    env = dict(os.environ, TZ="UTC", GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", "-C", str(M.ROOT), *a], input=data, capture_output=True, text=True, check=True, timeout=120, env=env).stdout.strip()


def push(relay):
    """mac 分支永远只有一个提交：结果，加一个“收到就启动一轮”的工作流。不留历史，也不碰代码。"""
    blob = lambda s: git("hash-object", "-w", "--stdin", data=s)
    tree = lambda *rows: git("mktree", data="".join(f"{m} {t} {h}\t{n}\n" for m, t, h, n in rows))
    wf = tree(("100644", "blob", blob((M.ROOT / "mac_helper/mac.yml").read_text("utf-8")), "mac.yml"))
    top = tree(("040000", "tree", tree(("040000", "tree", wf, "workflows")), ".github"), ("100644", "blob", blob(json.dumps(relay, ensure_ascii=False, separators=(",", ":"))), "relay.json"))
    git("push", "-q", "-f", "origin", f"{git('commit-tree', top, '-m', 'Mac 抓到的岗位')}:refs/heads/mac")


def warn(st, now, why):
    """连着6小时传不上去，就在屏幕右上角提醒一次，之后每天最多一次。"""
    since = dt.datetime.fromisoformat(st.setdefault("push_fail", now.isoformat(timespec="seconds")))
    told = st.get("told", "")
    if now - since >= dt.timedelta(hours=6) and (not told or now - dt.datetime.fromisoformat(told) >= dt.timedelta(days=1)):
        st["told"] = now.isoformat(timespec="seconds")
        subprocess.run(["osascript", "-e", 'display notification "Mac 补抓的结果传不到 GitHub，外资公司可能漏查。" with title "岗位提醒"'], capture_output=True)
    return f"，没传上去（从{since:%m-%d %H:%M}起）：{why}"


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("--all", action="store_true")
    a.add_argument("--dry", action="store_true")
    a = a.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    log = HOME / "log.txt"
    if log.exists() and log.stat().st_size > 500_000:
        os.truncate(log, 0)
    if not a.dry:
        try:  # 公司清单跟着仓库走，代码不自动更新
            git("fetch", "-q", "origin", "main")
            git("checkout", "-q", "FETCH_HEAD", "--", "config")
        except (subprocess.SubprocessError, OSError) as e:
            print(f"{now:%m-%d %H:%M} 连不上GitHub，这次跳过：{str(getattr(e, 'stderr', '') or e)[:120]}")
            return 0
    P, companies = M.load(M.ROOT / "config/profile.json", {}), M.load(M.ROOT / "config/companies.json", [])
    st, relay, cache = M.load(HOME / "state.json", {"sources": {}}), M.load(HOME / "relay.json", {}), M.load(HOME / "cache.json", {})
    tasks = [t for t in M.plan(companies, st, now, P, a.all) if mine(t[1])]
    good, bad = 0, []
    tasks.sort(key=lambda t: not any(c["star"] for c in t[2]))
    with cf.ThreadPoolExecutor(3) as ex:  # 分三队，自己的电脑不用排成一长队
        got = list(itertools.chain.from_iterable(ex.map(M.run_group, [tasks[i::3] for i in range(3)])))
    for key, s, cos, raw, err in got:
        v = st["sources"].setdefault(key, {})
        v["last_try"] = now.isoformat(timespec="seconds")
        if raw or isinstance(err, S.NoneNow):
            good += 1
            relay[key] = dict(at=v["last_try"], rows=enrich(raw, cos[0], P, now, cache), none=str(err) if err else "")
        else:
            bad.append(cos[0]["name"])
    names = {M.src_key(s) for c in companies for s in c["sources"]}
    relay = {k: v for k, v in relay.items() if k in names}
    cache = {k: v for k, v in cache.items() if (now.date() - dt.date.fromisoformat(v["at"])).days <= 30}
    keep = lambda: [M.save(HOME / f"{n}.json", x) for n, x in (("state", st), ("relay", relay), ("cache", cache))]
    keep()  # 先存本机，传不上去也不用重抓
    more = "，没有上传"
    if not a.dry and relay:
        try:
            push(relay)
            more = ""
            st.pop("push_fail", None), st.pop("told", None)
        except (subprocess.SubprocessError, OSError) as e:
            more = warn(st, now, (str(getattr(e, "stderr", "") or e).strip().splitlines() or [""])[-1][:140])
        keep()
    print(f"{now:%m-%d %H:%M} 查{len(tasks)}个，成功{good}个" + (f"，没抓到：{'、'.join(bad[:8])}" if bad else "") + more)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
