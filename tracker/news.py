"""公众号这一路：不碰微信本身，盯会转载公众号招聘推文的公开网站（高校就业网、学院官网）。

每个函数返回 [(编号, 标题, 链接, 日期, 单位)]。发现新公告后，按公司名对上我们的清单。
接口写法参考 xuhan242/finance-intern-radar（MIT）。
"""
import datetime as dt, re
from urllib.parse import urljoin
from . import program as G, sources as S


def ruc():
    """人大财金学院：条目大多直接链到微信原文，标题里列出多家公司。"""
    u = "http://sf.ruc.edu.cn/zyfz/xxfb/sxxx/index.htm"
    r = S.http("GET", u)
    r.encoding = "utf-8"
    out = []
    for li in re.findall(r'<li id="line_u\d+_\d+">(.*?)</li>', r.text, re.S):
        d, a = re.search(r"(\d{4}-\d{2}-\d{2})", li), re.search(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', li, re.S)
        if d and a:
            link = urljoin(u, a[1])
            out.append((link, S.text(a[2]), link, d[1], ""))
    return out


def sufe():
    j = S.http("POST", "https://career.sufe.edu.cn/career//zpxx/search/sxzpxx", headers={"Referer": "https://career.sufe.edu.cn/career/zpxx/sxzpxx"}).json()
    return [(x.get("zpxxid"), x.get("zpzt"), "https://career.sufe.edu.cn/career/zpxx/sxzpxx", x.get("fbrq"), x.get("dwmc")) for x in (j.get("data") or {}).get("list") or []]


def dufe():
    out = []
    for p in (1, 2):
        j = S.http("POST", "https://career.dufe.edu.cn/f/recruitmentinfo/ajax_frontRecruitinfo", data=f"pageNo={p}&pageSize=50&positionType=2&city=&title=&corporationNature=&corporationinfo.industry=",
                   headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "X-Requested-With": "XMLHttpRequest", "Referer": "https://career.dufe.edu.cn/f/recruitmentinfo/frontRecruitinfo?positionType=2"}).json()
        rows = (j.get("object") or {}).get("list") or []
        out += [(x.get("id"), x.get("title"), x.get("url") or "https://career.dufe.edu.cn/f/recruitmentinfo/frontRecruitinfo?positionType=2", x.get("startTime"), (x.get("corporationinfo") or {}).get("name")) for x in rows]
        if len(rows) < 50:
            break
    return out


def zuel():
    j = S.http("GET", "https://jyzx.zuel.edu.cn/api/publicly/recruit/list?page=1&limit=100&title=实习", headers={"Referer": "https://jyzx.zuel.edu.cn/home/career?type=1"}).json()
    return [(x.get("id"), x.get("title"), "https://jyzx.zuel.edu.cn/home/career?type=1", (x.get("createTime") or "").replace("/", "-"), x.get("companyName")) for x in j.get("data") or []]


def zju():
    b = ("send_by_bootstrap_table=true&searchModel.inputType=%7B%22zpzt%22%3A%5B%22%22%5D%2C%22zwmc%22%3A%5B%22%22%5D%2C%22dwmc%22%3A%5B%22%22%5D%7D"
         "&searchModel.selectType=%7B%22zwlbdm%22%3A%5B%221016%22%5D%2C%22zpdxdm%22%3A%5B%222%22%5D%7D&searchModel.dateType=%7B%7D&searchModel.numberType=%7B%7D&searchModel.inputSqlType=0&queryModel.showCount=15&queryModel.currentPage=")
    ref = "https://www.career.zju.edu.cn/jyxt/sczp/zpztgl/cxZpztList.zf?xxdm=10335"
    out = []
    for p in (1, 2):
        rows = S.http("POST", "https://www.career.zju.edu.cn/jyxt/sczp/zpztgl/getZpztdwList.zf", data=b + str(p), headers={"Content-Type": "application/x-www-form-urlencoded", "X-Requested-With": "XMLHttpRequest", "Referer": ref}).json().get("items") or []
        out += [(x.get("ztid"), x.get("zpzt"), ref, x.get("fbsj"), x.get("dwmc")) for x in rows]
        if len(rows) < 15:
            break
    return out


def cuhksz():
    out = []
    for p in (1, 2):
        t = S.http("GET", f"https://career.cuhk.edu.cn/job/search?d_category=102&page={p}", headers={"Referer": "https://career.cuhk.edu.cn/job/search"}, timeout=60).text
        c = re.findall(r'<div class="sousuo_list_com"><a[^>]*>(.*?)</a></div>.*?<a target="_blank" href="(/job/view/id/\d+)"[^>]*>(.*?)</a>.*?发布时间：(\d{4}-\d{2}-\d{2})', t, re.S)
        out += [(h, S.text(ti), "https://career.cuhk.edu.cn" + h, d, S.text(o)) for o, h, ti, d in c]
        if len(c) < 20:
            break
    return out


SITES = {"news_ruc": (ruc, "人大财金公众号"), "news_sufe": (sufe, "上财就业网"), "news_dufe": (dufe, "东财就业网"), "news_zuel": (zuel, "中南财就业网"), "news_zju": (zju, "浙大就业网"), "news_cuhksz": (cuhksz, "港中深就业网")}
HOURS = 3
WANT = re.compile(r"实习|暑期|暑假|夏季|校招|校园招聘|管培|intern|summer|graduate", re.I)


GENERIC = set("中国 集团 银行 证券 基金 保险 资本 资产 资产管理 资管 投资 投资管理 国际 金融 科技 控股 香港 期货 信托 汽车 能源 人寿 互联网 有限公司".split())
NOT = re.compile("国投泰康")  # 名字里带别家公司名的，先抹掉


def matcher(companies):
    """公司名 -> 公司。中文名至少2个字，英文名要整词匹配。长名字优先，避免“中信”误配。"""
    al = []
    for c in companies:
        names = set(c["feed"])
        names |= {re.sub(r"(股份)?(有限)?(公司|集团)$", "", n) for n in names}
        for n in names:
            if re.fullmatch(r"[\u4e00-\u9fff]{2,}", n) and n not in GENERIC:
                al.append((len(n), re.compile(re.escape(n)), c))
            elif re.search(r"[A-Za-z]", n) and len(n) >= 4 and not re.search(r"[\u4e00-\u9fff]", n):
                al.append((len(n), re.compile(r"(?<![A-Za-z])" + re.escape(n) + r"(?![A-Za-z])", re.I), c))
    al.sort(key=lambda x: -x[0])

    def find(t):
        t, out = NOT.sub("■", t), []
        for _, rx, c in al:
            if rx.search(t):
                t = rx.sub("■", t)
                if c not in out:
                    out.append(c)
        return out
    return find


def absorb(key, rows, st, find, progs, now, summer_year=2027):
    """返回这次新出现、值得告诉你的公告。单家公司明确写了今年暑期的，直接算项目开了。"""
    seen, first, today = st.setdefault("news", {}), key not in st.setdefault("news_ready", []), now.date()
    out = []
    for i, title, url, date, org in rows:
        k, title, date = f"{key}:{i}", S.text(title), str(date or "")[:10]
        if k in seen:
            continue
        seen[k] = today.isoformat()
        try:
            age = (today - dt.date.fromisoformat(date)).days
        except ValueError:
            age = 0
        if age > (14 if first else 45) or not WANT.search(title):
            continue
        cos = find(f"{org or ''} {title}")
        summer = bool(re.search("暑期|暑假|夏季|summer", title, re.I))
        old = re.search(r"2027\s*届|2026", title) and not re.search(r"2028\s*届|2027\s*年.{0,8}(暑|实习)", title)
        if not cos and not (summer and not old):
            continue
        n = dict(title=title, url=url, date=date, site=SITES[key][1], org=org or "", companies=[c["name"] for c in cos], star=any(c["star"] for c in cos), hot=False)
        if summer and not old and len(cos) == 1 and re.search(rf"2028\s*届|{summer_year}", title):
            G.mark(progs, cos[0], "summer", str(summer_year), f"{SITES[key][1]}：{title}", url, today.isoformat(), key, False, first)
            n["hot"] = True
        n["now"] = not first and not n["hot"] and n["star"] and (summer or "2028" in title) and not old
        out.append(n)
    if first:
        st["news_ready"].append(key)
    lim = (today - dt.timedelta(120)).isoformat()
    for k in [k for k, v in seen.items() if v < lim and k.split(":")[0] in SITES]:
        if not any(k == f"{key}:{r[0]}" for r in rows):
            del seen[k]
    return out


def line(n):
    """邮件里的一条：标题、来源、对上的公司"""
    say = "；".join(x for x in (n["date"], n["site"], "涉及：" + "、".join(n["companies"][:8]) if n["companies"] else n["org"] and "单位：" + n["org"]) if x)
    return (n["title"], n["url"], say)
