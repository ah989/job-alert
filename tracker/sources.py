"""抓取层：每种招聘系统一个函数，输入 source 配置，输出统一格式的岗位列表。

统一格式：id, title, url, loc, posted, kind, jd, deadline
kind: intern=实习频道, campus=校招频道, ""=混合列表
北森 / 大易 / Moka / 平安 / 中信证券 / 招商银行 的接口写法参考
xuhan242/finance-intern-radar（MIT License, Copyright (c) 2026 finance-intern-radar authors）。
"""
import base64, html, json, re, ssl, threading, time
from urllib.parse import urljoin, urlencode, urlsplit, quote
import requests, requests.adapters

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
_tl = threading.local()


class NoneNow(Exception):
    """确认过接口正常，只是现在没有实习、校招或香港内地的岗位。不算抓取失败。"""


class _OldTLS(requests.adapters.HTTPAdapter):
    """几家银行和券商的服务器还在用旧的TLS握手方式，新版OpenSSL默认拒绝。只放宽这一项，证书照常校验。"""
    def init_poolmanager(self, *a, **kw):
        c = ssl.create_default_context()
        c.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
        return super().init_poolmanager(*a, ssl_context=c, **kw)


def http(method, url, **kw):
    s = getattr(_tl, "s", None)
    if s is None:
        s = _tl.s = requests.Session()
        s.headers.update(UA)
    kw.setdefault("timeout", 25)
    try:
        r = s.request(method, url, **kw)
    except requests.exceptions.SSLError as e:
        if "LEGACY_RENEGOTIATION" not in str(e):
            raise
        s.mount("https://" + urlsplit(url).netloc, _OldTLS())
        r = s.request(method, url, **kw)
    except (requests.ConnectionError, requests.Timeout):
        r = None
    if r is None or r.status_code in (500, 502, 503, 504):
        time.sleep(3)  # 偶尔的网络抖动，隔几秒再试一次
        r = s.request(method, url, **kw)
    for _ in range(2):
        after = r.headers.get("Retry-After") or "" if r.status_code == 429 else ""
        if not after.isdigit():  # 没说要等多久的429不硬试，下一轮再来
            break
        time.sleep(min(int(after), 60))
        r = s.request(method, url, **kw)
    r.raise_for_status()
    time.sleep(1 if "myworkdayjobs.com" in url else 0.2)  # GitHub 的服务器和很多人共用出口，Workday 限流很严，放慢
    return r


def text(x):
    x = html.unescape(html.unescape(str(x or "")))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip()


def job(id, title, url, loc="", posted="", kind="", jd="", deadline=""):
    return dict(id=str(id), title=text(title), url=url, loc=text(loc), posted=str(posted or "")[:10], kind=kind, jd=text(jd), deadline=str(deadline or "")[:10])


# ---------- 国际系统 ----------
WD_QUERIES = ["Hong Kong intern", "Hong Kong graduate", "China intern", "Shanghai graduate"]


def workday(s):
    base = f"https://{s['host']}/wday/cxs/{s['tenant']}/{s['board']}"
    out = {}
    for q in WD_QUERIES:
        for off in (0, 20):
            ask = lambda: http("POST", f"{base}/jobs", json={"appliedFacets": {}, "limit": 20, "offset": off, "searchText": q}).json()
            try:
                j = ask()
            except requests.HTTPError as e:
                if not out or e.response.status_code != 429:
                    raise
                time.sleep(10)  # 查到一半被限流，歇一下把剩下的查完
                j = ask()
            rows = j.get("jobPostings") or []
            for r in rows:
                p = r.get("externalPath")
                if p:
                    # 多地点岗位的 locationsText 是 "3 Locations"，路径里通常带主要地点
                    out[p] = job((r.get("bulletFields") or [p])[0] or p, r.get("title"), f"https://{s['host']}/{s['board']}{p}", f"{r.get('locationsText') or ''} {p.split('/')[2] if p.count('/') > 2 else ''}")
                    out[p]["detail"] = base + p
            if len(rows) < 20:
                break
    if not out:
        n = http("POST", f"{base}/jobs", json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""}).json().get("total")
        if n:
            raise NoneNow(f"全站{n}个岗位，没有香港或内地的")
    return list(out.values())


def detail(j):
    """只给值得看的岗位读详情页，补上JD。"""
    return workday_detail(j) if "/wday/" in j["detail"] else beisen_html_detail(j)


def workday_detail(j):
    i = http("GET", j["detail"]).json().get("jobPostingInfo") or {}
    locs = [i.get("location") or ""] + (i.get("additionalLocations") or [])
    j.update(jd=text(i.get("jobDescription")), loc=" / ".join(x for x in locs if x) or j["loc"], posted=(i.get("startDate") or "")[:10], deadline=(i.get("endDate") or "")[:10])


def greenhouse(s):
    err = None
    for host in ("boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"):
        try:
            j = http("GET", f"https://{host}/v1/boards/{s['board']}/jobs?content=true").json()
            return [job(r["id"], r["title"], r["absolute_url"], (r.get("location") or {}).get("name"), r.get("first_published") or r.get("updated_at"), "", r.get("content"), r.get("application_deadline")) for r in j["jobs"]]
        except requests.HTTPError as e:
            err = e
    raise err


def lever(s):
    rows = http("GET", f"https://api.lever.co/v0/postings/{s['board']}?mode=json").json()
    out = []
    for r in rows:
        c = r.get("categories") or {}
        jd = " ".join([r.get("descriptionPlain") or ""] + [f"{x.get('text')} {x.get('content')}" for x in r.get("lists") or []] + [r.get("additionalPlain") or ""])
        out.append(job(r["id"], r["text"], r["hostedUrl"], " / ".join(c.get("allLocations") or [c.get("location") or ""]), time.strftime("%Y-%m-%d", time.gmtime((r.get("createdAt") or 0) / 1000)), "", f"{c.get('commitment') or ''} {jd}"))
    return out


def smartrecruiters(s):
    out, off = [], 0
    while off < 2000:
        j = http("GET", f"https://api.smartrecruiters.com/v1/companies/{s['board']}/postings?limit=100&offset={off}").json()
        for r in j.get("content") or []:
            l = r.get("location") or {}
            out.append(job(r["id"], r["name"], f"https://jobs.smartrecruiters.com/{s['board']}/{r['id']}", f"{l.get('city') or ''} {l.get('country') or ''}", r.get("releasedDate")))
        off += 100
        if off >= (j.get("totalFound") or 0):
            break
    return out


def workable(s):
    j = http("GET", f"https://apply.workable.com/api/v1/widget/accounts/{s['board']}?details=true").json()
    return [job(r.get("shortcode"), r.get("title"), r.get("url"), f"{r.get('city') or ''} {r.get('country') or ''}", r.get("published_on"), "", r.get("description")) for r in j.get("jobs") or []]


def oracle(s):
    out = {}
    for kw in ("intern", "graduate", "summer analyst"):
        f = f"findReqs;siteNumber={s['site']},limit=50,keyword={quote(kw)},sortBy=POSTING_DATES_DESC"
        j = http("GET", f"https://{s['host']}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations&finder={f}").json()
        for it in j.get("items") or []:
            for r in it.get("requisitionList") or []:
                locs = [r.get("PrimaryLocation") or ""] + [x.get("Name") or "" for x in r.get("secondaryLocations") or []]
                out[r["Id"]] = job(r["Id"], r["Title"], f"https://{s['host']}/hcmUI/CandidateExperience/en/sites/{s['site']}/job/{r['Id']}", " / ".join(locs), r.get("PostedDate"), "", r.get("ShortDescriptionStr"), r.get("PostingEndDate"))
    return list(out.values())


def successfactors(s):
    out = {}
    for q in ("intern", "graduate", "trainee"):
        t = http("GET", f"{s['base']}/search/?q={q}&sortColumn=referencedate&sortDirection=desc").text
        for row in re.findall(r"<tr[^>]*data-row.*?</tr>", t, re.S | re.I):
            m = re.search(r'<a[^>]+href="([^"]+/job/[^"]+|/job/[^"]+)"[^>]*>(.*?)</a>', row, re.S)
            if not m:
                continue
            loc = re.search(r'class="jobLocation"[^>]*>(.*?)</span>', row, re.S)
            u = urljoin(s["base"], html.unescape(m[1]))
            i = (re.findall(r"/(\d+)/?$", u) or [u])[0]
            out[i] = job(i, m[2], u, loc[1] if loc else "")
        # 另一种版式：岗位是卡片，不是表格行
        for tile in re.findall(r'<li class="job-tile.*?</li>', t, re.S):
            m = re.search(r'<a class="jobTitle-link[^>]*href="([^"]+)"[^>]*>(.*?)</a>', tile, re.S)
            if m:
                loc = re.search(r'id="[^"]*section-location-value"[^>]*>(.*?)</div>', tile, re.S)
                u = urljoin(s["base"], html.unescape(m[1]))
                i = (re.findall(r"/(\d+)/?$", u) or [u])[0]
                out[i] = job(i, m[2], u, loc[1] if loc else "")
    return list(out.values())


# ---------- 国内系统 ----------
def _beisen_page(s, cat, page):
    return http("POST", f"{s['base']}/api/Jobad/GetJobAdPageList", headers={"Origin": s["base"], "Referer": f"{s['base']}/jobs"},
                json={"PageIndex": page, "PageSize": 100, "LocId": [], "Category": [cat], "KeyWords": "", "SpecialType": 0, "PortalId": "", "DisplayFields": ["Category", "Kind", "LocId", "PostDate", "Org"]}).json()


def beisen(s):
    out = {}
    for cat, kind in (("3", "intern"), ("2", "campus")):
        for page in range(30):
            j = _beisen_page(s, cat, page)
            rows = j.get("Data") if isinstance(j, dict) else None
            for r in rows or []:
                k = "intern" if "实习" in f"{r.get('Kind')}{r.get('Category')}{r.get('JobAdName')}" else kind
                end = "" if str(r.get("EndTime") or "0001").startswith("0001") else r["EndTime"]
                path = "intern" if kind == "intern" else "campus"
                out[r["Id"]] = job(r["Id"], r.get("JobAdName"), f"{s['base']}/{path}/detail?jobAdId={r['Id']}", "、".join(r.get("LocNames") or []), r.get("PostDate"), k, f"{r.get('Duty') or ''} {r.get('Require') or ''}", end)
            if len(rows or []) < 100:
                break
    if not out:
        j = _beisen_page(s, "1", 0)  # 社招有岗位，说明接口没变，只是没开实习和校招
        if isinstance(j, dict) and j.get("Data"):
            raise NoneNow(f"实习和校招频道是空的，社招有{j.get('Count') or len(j['Data'])}个")
    return list(out.values())


def _cells(row, tag):
    return re.findall(rf"<{tag}\b([^>]*)>(.*?)</{tag}>", row, re.S)


def beisen_html(s):
    """北森旧版官网：没有接口，岗位直接写在网页里。按表头找“工作地点”“发布时间”在第几列。"""
    out, seen_list = {}, False
    if not s.get("intern"):  # 只知道域名时，从首页导航里找两个频道的地址
        nav = {text(b): html.unescape(a) for a, b in re.findall(r'<a\b[^>]*href="(/[^"#]*)"[^>]*>(.*?)</a>', re.sub(r"(?s)<!--.*?-->", "", http("GET", s["base"] + "/").text), re.S)}
        pick = lambda w: next((u for n, u in nav.items() if w in n and "登录" not in n), None)
        s = dict(s, intern=pick("实习"), campus=pick("校园") or pick("校招"))
        if not s["intern"] and not s["campus"]:
            raise RuntimeError("首页导航里没找到实习或校招频道")
    for path, kind in ((s["intern"], "intern"), (s["campus"], "campus")):
        if not path:
            continue
        url = s["base"] + path
        for _ in range(15):
            t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>|<!--.*?-->", "", http("GET", url).text)
            m = re.search(r'<h1 class="zwlbt">.*?</h1>', t, re.S)
            if m:  # 列表版式
                head, tag, rows = m[0], "span", re.findall(r'<li>(?:(?!</li>).)*?<h1 class="zwlblit">.*?</li>', t, re.S)
            else:  # 表格版式，第一行是表头
                tabs = re.findall(r"<table.*?</table>", t, re.S)
                k = next((i for i, x in enumerate(tabs) if re.search("职位名称|招聘岗位", x)), len(tabs))
                trs = re.findall(r"<tr\b.*?</tr>", " ".join(tabs[k:]), re.S)  # 有的站表头和内容分成两张表
                head, tag, rows = (trs or [""])[0], "td", trs[1:]
            cols = [text(b) for _, b in _cells(head, "span" if m else "t[dh]")]
            at = lambda *names: next((i for i, c in enumerate(cols) if c in names), None)
            name, loc, date = at("职位名称", "招聘岗位"), at("工作地点"), at("发布时间", "发布日期")
            seen_list |= name is not None
            for row in rows if name is not None else []:
                top = re.search(r'<h1 class="zwlblit">.*?</h1>', row, re.S)
                c = _cells(top[0] if top else row, tag)
                get = lambda i: "" if i is None or i >= len(c) else text((re.search(r'title="([^"]*)"', c[i][0]) or re.search(r'<a [^>]*title="([^"]*)"', c[i][1]) or [0, ""])[1] or c[i][1])
                i = re.search(r'zpdetail/(\d+)|jobId=(\d+)|jobadid="(\d+)"', row)
                if not i or not get(name):
                    continue
                link = re.search(r'href="(/[^"]*(?:zpdetail/|jobId=)\d+)"', row)
                jd = " ".join(re.findall(r'class="zwmsr">(.*?)</div>', row, re.S))
                i = i[1] or i[2] or i[3]
                j = out[i] = job(i, get(name), s["base"] + link[1] if link else s["base"] + path, get(loc), get(date), "intern" if kind == "intern" or "实习" in get(name) else kind, jd)
                if link and not jd:
                    j["detail"] = j["url"]
                if j["title"].endswith("..."):  # 列表里标题被截断，去详情页拿完整的
                    beisen_html_detail(j)
            nxt = re.search(r"""href=['"]([^'"]+)['"][^>]*class="next">\s*下一页""", t)
            if not nxt or not rows:
                break
            url = urljoin(s["base"] + "/", html.unescape(nxt[1]))
    if not out and seen_list:
        raise NoneNow("实习和校招页面能打开，但列表是空的")
    return list(out.values())


def beisen_html_detail(j):
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>|<!--.*?-->", "", http("GET", j["detail"] if j.get("detail") else j["url"]).text)
    stem = text(j["title"]).rstrip(". ")
    full = next((x for x in (text(h) for h in re.findall(r"<h\d[^>]*>(.*?)</h\d>", t, re.S)) if x.startswith(stem)), "")
    t = text(t)
    k = t.rfind(full or stem)
    j.update(title=full or j["title"], jd=t[k:k + 3000] if k >= 0 else "")


def _moka_open(p):
    # Moka 网页把公开岗位列表编码后下发，密钥随响应一起给浏览器；这里做和网页相同的解码
    if "necromancer" not in p:
        return p  # 海外站（hire-r1）直接返回原文
    from Crypto.Cipher import AES
    d = AES.new(p["necromancer"].encode(), AES.MODE_CBC, b"de7c21ed8d6f50fe").decrypt(base64.b64decode(p["data"]))
    return json.loads(d[:-d[-1]].decode("utf-8", "replace"))


def moka(s):
    h = s.get("host") if "mokahr.com" in (s.get("host") or "") else "app.mokahr.com"
    campus = s["path"] in ("campus-recruitment", "campus_apply")
    web, out, off = f"https://{h}", [], 0
    while off < 1000:
        j = _moka_open(http("POST", web + "/api/outer/ats-apply/website/jobs/v2", json={"orgId": s["org"], "siteId": s["site"], "locale": "zh-CN", "limit": 50, "offset": off}).json())
        rows = (j.get("data") or {}).get("jobs") or []
        for r in rows:
            locs = [" ".join(dict.fromkeys(v for v in (x.get("country"), x.get("provinceName") or x.get("province"), x.get("cityName") or x.get("city")) if v)) for x in r.get("locations") or [] if isinstance(x, dict)]
            intern = "实习" in f"{r.get('commitment')}{r.get('title')}" or re.search(r"\bintern", r.get("title") or "", re.I)
            out.append(job(r["id"], r.get("title"), f"{web}/{s['path']}/{s['org']}/{s['site']}#/job/{r['id']}", "、".join(x for x in locs if x), r.get("publishedAt") or r.get("openedAt"), "intern" if intern else "campus" if campus else "", r.get("jobDescription")))
        if len(rows) < 50:
            break
        off += 50
    if not out:
        if j.get("code") != 0:
            raise RuntimeError(f"Moka返回 {j.get('code')} {j.get('msg')}")
        raise NoneNow("招聘站还在，目前0个岗位")
    return out


def feishu(s):
    base = f"https://{s['host']}"
    h = {"website-path": s["path"], "Referer": f"{base}/{s['path']}/position", "Origin": base}
    tok = http("POST", f"{base}/api/v1/csrf/token", json={"portal_entrance": 1}, headers=h).json()["data"]["token"]
    h["x-csrf-token"] = tok
    out, off = [], 0
    while off < 10000:
        body = {"keyword": "", "limit": 1000, "offset": off, "job_category_id_list": [], "tag_id_list": [], "location_code_list": [], "subject_id_list": [], "recruitment_id_list": [], "portal_type": 3, "job_function_id_list": [], "portal_entrance": 1}
        d = http("POST", f"{base}/api/v1/search/job/posts", json=body, headers=h, cookies={"atsx-csrf-token": quote(tok, safe="")}, timeout=60).json().get("data") or {}
        rows = d.get("job_post_list") or []
        for r in rows:
            rt = ((r.get("recruit_type") or {}).get("name") or "") + (((r.get("recruit_type") or {}).get("parent") or {}).get("name") or "")
            kind = "intern" if "实习" in rt + (r.get("title") or "") else "campus" if "校" in rt or s["path"].startswith("campus") else ""
            cities = r.get("city_list") or ([r["city_info"]] if r.get("city_info") else [])
            out.append(job(r["id"], r.get("title"), f"{base}/{s['path']}/position/{r['id']}/detail", "、".join(c.get("name") or "" for c in cities), time.strftime("%Y-%m-%d", time.gmtime((r.get("publish_time") or 0) / 1000)), kind, f"{r.get('description') or ''} {r.get('requirement') or ''}"))
        off += 1000
        if len(rows) < 1000:
            break
    return out


def hotjob(s):
    out = {}
    if not s.get("su"):  # 只知道域名时，从首页里找租户编号
        r = http("GET", f"https://{s['host']}/")
        m = re.search(r"SU[0-9a-f]{24}", r.url + r.text)
        if not m:  # 有的首页是空壳，和网页一样去问一次租户地址
            r = http("POST", f"https://{s['host']}/wecruit/common/getSLD", data=f"sld={s['host']}", headers={"Content-Type": "application/x-www-form-urlencoded"})
            m = re.search(r"SU[0-9a-f]{24}", r.text)
        if not m:
            raise RuntimeError("首页里没找到租户编号")
        s = dict(s, su=m[0])
    for rt, kind in ((12, "intern"), (1, "campus"), (2, "")):
        if rt == 2 and out:
            break  # 社招只用来确认接口正常
        for page in range(1, 41):
            h = {"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "X-Requested-With": "XMLHttpRequest", "Origin": f"https://{s['host']}", "Referer": f"https://{s['host']}/{s['su']}/pb/interns.html"}
            j = http("POST", f"https://{s['host']}/wecruit/positionInfo/listPosition/{s['su']}", params={"iSaJAx": "isAjax", "request_locale": "zh_CN"}, headers=h, data=f"isFrompb=true&recruitType={rt}&pageSize=15&currentPage={page}").json()
            rows = ((j.get("data") or {}).get("pageForm") or {}).get("pageData") or []
            if rt == 2 and rows:
                raise NoneNow("实习和校招频道是空的，社招有岗位")
            for r in rows:
                end = "" if str(r.get("endDate") or "3").startswith("3") else r["endDate"]
                u = f"https://{s['host']}/{s['su']}/pb/{'interns' if kind == 'intern' else 'school'}.html?postKey={quote(r.get('postName') or '')}"
                out[r["postId"]] = job(r["postId"], r.get("postName"), u, r.get("workPlaceStr"), r.get("publishFirstDate") or r.get("publishDate"), kind, f"{r.get('projectName') or ''} {r.get('educationStr') or ''}", end)
            if len(rows) < 15:
                break
    if not out and str(j.get("state")) == "200":  # 官网不存在时会返回500，所以这里是真的没有岗位
        raise NoneNow("招聘站正常，三个频道目前都是0个岗位")
    return list(out.values())


def hotjob_wt(s):
    out = {}
    for rt, kind in ((12, "intern"), (1, "campus")):
        for page in range(1, 15):
            rows = http("GET", f"{s['base']}/web/json/position/list?pageNo={page}&pageSize=20&recruitType={rt}", headers={"Referer": f"{s['base']}/web/index/interns"}).json().get("postList") or []
            for r in rows:
                out[r["postId"]] = job(r["postId"], r.get("postName"), f"{s['base']}/web/index?brandCode=1&recruitType={rt}#postId={r['postId']}", r.get("workPlace"), r.get("publishDate"), kind)
            if len(rows) < 20:
                break
    return list(out.values())


def pingan(s):
    out = []
    for pt, kind in (("2", "intern"), ("1", "campus")):
        j = http("POST", "https://campus.pingan.com/zztj-recruit-talent-webserver/rctt/candidate/position/campus/positionSearch/queryPositionPage", headers={"Origin": "https://campus.pingan.com", "Referer": "https://campus.pingan.com/internStudent"},
                 json={"PageNum": 1, "businessUnitId": "", "pageSize": 300, "positionCategoryId": "", "wecruitId": "6c1db1bba8c33deab19a733ec785711a", "positionType": pt, "wecruitPlatform": True, "workCity": "", "interviewCity": ""}).json()
        if str(j.get("responseCode")) != "10001":
            raise RuntimeError(f"平安接口返回 {j.get('responseCode')}")
        for r in (j.get("data") or {}).get("list") or []:
            if s.get("unit") and s["unit"] not in (r.get("businessUnitName") or ""):
                continue
            out.append(job(r["idPosition"], r.get("positionName"), f"https://campus.pingan.com/positionDetail?positionId={r['idPosition']}", r.get("workCity"), r.get("publishDate") or r.get("createdDate"), kind, f"{r.get('businessUnitName') or ''} {r.get('duty') or ''} {r.get('qualification') or ''}"))
    return out


CITICS_API = "https://global-kong.citics.com/api/v1/recruit/getPositionList"
CITICS_WEB = "https://careers.citics.com"


def _citics_batches():
    """每一季的批次号写在官网脚本里，换季就变。读不到就用已知的旧批次号。"""
    known = {"interns": "58", "summerInterns": "60", "headquarters": "63"}
    try:
        app = re.search(r'src="(/js/app\.(\d+)\.js)"', http("GET", f"{CITICS_WEB}/headquarters/interns").text)
        js = http("GET", CITICS_WEB + app[1]).text
        for i in list(dict.fromkeys(re.findall(r"\.e\((\d+)\)", js)))[:12]:
            t = http("GET", f"{CITICS_WEB}/js/{i}.{app[2]}.js").text
            if "summerInterns:{recruitType" in t:
                found = {k: re.search(rf'[{{,]{k}:\{{recruitType[^}}]*?batchId:"?(\d+)', t) for k in known}
                return {k: m[1] if m else known[k] for k, m in found.items()}
    except (requests.RequestException, TypeError):
        pass
    return known


def citics(s):
    b, out = _citics_batches(), {}
    hq = {"deptype": "Headquarter"}
    for page_path, kind, q in (("/summer/interns", "intern", {**hq, "practice": "1", "batchId": b["summerInterns"]}), ("/headquarters/interns", "intern", {**hq, "practice": "1", "batchId": b["interns"]}),
                               ("/branch/interns", "intern", {"deptype": "Branch", "practice": "1"}), ("/campus/headquarters", "campus", {**hq, "practice": "0", "batchId": b["headquarters"]}), ("/campus/branch", "campus", {"deptype": "Branch"})):
        for page in range(1, 10):
            d = {"sysNo": "CSE001", "recruitType": "08", **q, "pageNo": str(page), "pageSize": "50"}
            j = http("POST", CITICS_API, data=urlencode(d), headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8", "Origin": CITICS_WEB, "Referer": CITICS_WEB + page_path}).json()
            if j.get("errorCode") != 0:
                raise RuntimeError(f"中信接口返回 {j.get('errorCode')}")
            rows = j.get("positionList") or []
            for r in rows:
                out.setdefault(r["positionNo"], job(r["positionNo"], r.get("positionName"), CITICS_WEB + page_path, r.get("workplace"), "", kind, f"{r.get('deptName') or ''} {r.get('positionDesc') or ''} {r.get('qualification') or ''}"))
            if len(rows) < 50:
                break
    return list(out.values())


def cmbchina(s):
    out = []
    for page in range(1, 10):
        j = http("POST", "https://career.cmbchina.com/api/campusRecruitmentWebsite/job/getList", headers={"Referer": f"https://career.cmbchina.com/positionlist/{s['rt']}"},
                 json={"orgIdList": [], "keywords": "", "locationIdList": [], "pageIndex": page, "pageSize": 50, "recruitmentTypeId": s["rt"], "jobTypeIdList": []}).json()
        if j.get("returnCode") != "SUC0000":
            raise RuntimeError(f"招行接口返回 {j.get('returnCode')}")
        rows = (j.get("body") or {}).get("data") or []
        out += [job(r["publishGID"], r.get("jobDisplay"), f"https://career.cmbchina.com/positionDetail/school?publishId={r['publishGID']}", r.get("locationName"), "", "intern", r.get("branchCodeName"), r.get("expiredOn")) for r in rows]
        if len(rows) < 50:
            break
    return out


def cmbc(s):
    out = []
    for page in range(1, 10):
        j = http("POST", "https://career.cmbc.com.cn/portal/rest/careerrecruitment/search.view", data=f"view=careerRecruitmentList&pageNo={page}&pageSize=100&searchRecruitmentIds=trainee",
                 headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": "https://career.cmbc.com.cn/#/app/recruitmentlist/trainee"}).json()
        rows = (j.get("data") or {}).get("items") or []
        out += [job(r["id"], r.get("careerRecruitment_career_name"), f"https://career.cmbc.com.cn/#/app/recruitmentview/{r['id']}", r.get("careerRecruitment_regions_name"), r.get("careerRecruitment_career_publishDate"), "intern", r.get("careerRecruitment_career_enterprise_name")) for r in rows]
        if len(rows) < 100:
            break
    return out


def gtht(s):
    """国泰海通：岗位直接写在网页里，每页30个。recruit1是实习，recruit2是校招。"""
    out, ok = {}, False
    for path, kind in (("recruit1", "intern"), ("recruit2", "campus")):
        for p in range(1, 15):
            u = f"https://hr.gtht.com/recruitment/main/{path}"
            t = http("GET", u).text if p == 1 else http("POST", u, data={"n": 1, "systemjobtype": s.get(path, ""), "p": p}, headers={"X-Requested-With": "XMLHttpRequest", "Referer": u}).text
            ok |= "没有符合条件的职位" in t
            rows = re.findall(r"<ul[^>]*>\s*<li class=\"list-li\">.*?</ul>", t, re.S)
            new = 0
            for r in rows:
                c, i = re.findall(r'<span title="([^"]*)" class="con">', r), re.search(r"data-job_id='(\d+)'", r)
                if i and len(c) >= 5 and i[1] not in out:
                    jd = r[r.find("job-description-li"):]
                    out[i[1]] = job(i[1], c[0], u, c[4], "", "intern" if "实习" in c[0] else kind, f"{c[1]} {c[2]} {jd}")
                    new += 1
            if len(rows) < 30 or not new:
                break
    if not out and ok:
        raise NoneNow("实习和校招页面能打开，目前没有职位")
    return list(out.values())


day = lambda ms: time.strftime("%Y-%m-%d", time.gmtime(ms / 1000 + 8 * 3600)) if ms else ""


def alibaba(s):
    """阿里校招：先列出开放的批次（应届生、日常实习等），再逐批读岗位。令牌是打开网页时发的匿名cookie，不用登录。"""
    b, out = "https://campus-talent.alibaba.com", {}
    http("GET", f"{b}/campus/position")
    h, base = {"Referer": f"{b}/campus/position", "Origin": b}, {"channel": "campus_group_official_site", "language": "zh"}
    post = lambda path, body: (http("POST", f"{b}{path}?_csrf={_tl.s.cookies.get('XSRF-TOKEN')}", json={**base, **body}, headers=h).json().get("content") or {})
    c = post("/searchCondition/listBatch", {})
    batches = {x["id"]: (x, k) for k in ("topTalentPlan", "graduate", "internship") for x in c.get(k) or []}
    if not batches:
        raise RuntimeError("阿里接口没有返回招聘批次")
    for i, (x, k) in batches.items():
        kind = "intern" if k == "internship" or "实习" in x["name"] else "campus"
        for p in range(1, 21):
            rows = post("/position/search", {"batchId": i, "pageIndex": p, "pageSize": 50}).get("datas") or []
            for r in rows:
                out[r["id"]] = job(r["id"], r.get("name"), f"{b}/campus/position/{r['id']}", "、".join(r.get("workLocations") or []), day(r.get("publishTime") or r.get("modifyTime")), kind, f"{x['name']} {x.get('remark') or ''} {r.get('description') or ''} {r.get('requirement') or ''}")
            if len(rows) < 50:
                break
    return list(out.values())


def meituan(s):
    out, rows = {}, []
    for code, k, p in ((c, k, p) for c, k in (("2", "intern"), ("1", "campus")) for p in range(1, 21)):  # jobType：1应届生，2实习，3社招
        if p > 1 and len(rows) < 100:
            continue
        d = http("POST", "https://zhaopin.meituan.com/api/official/job/getJobList", headers={"Referer": "https://zhaopin.meituan.com/web/position"},
                 json={"page": {"pageNo": p, "pageSize": 100}, "jobShareType": "1", "keywords": "", "cityList": [], "department": [], "jfJgList": [], "jobType": [{"code": code, "subCode": []}], "typeCode": [], "specialCode": []}).json().get("data") or {}
        rows = d.get("list") or []
        for r in rows:
            kind = "intern" if "实习" in (r.get("name") or "") else k
            out.setdefault(r["jobUnionId"], job(r["jobUnionId"], r.get("name"), f"https://zhaopin.meituan.com/web/position/detail?jobUnionId={r['jobUnionId']}", "、".join(c.get("name") or "" for c in r.get("cityList") or []), day(r.get("refreshTime") or r.get("firstPostTime")), kind, f"{r.get('projectName') or ''} {r.get('jobDuty') or ''} {r.get('jobRequirement') or ''}"))
    return list(out.values())


def xiaohongshu(s):
    out = {}
    for rt in ("intern", "campus"):
        for p in range(1, 31):
            rows = (http("POST", "https://job.xiaohongshu.com/websiterecruit/position/pageQueryPosition", json={"positionName": "", "pageNum": p, "pageSize": 100, "recruitType": rt}, headers={"Referer": "https://job.xiaohongshu.com/campus/position", "Origin": "https://job.xiaohongshu.com"}).json().get("data") or {}).get("list") or []
            for r in rows:
                kind = "intern" if rt == "intern" or "实习" in (r.get("positionName") or "") else "campus"
                out.setdefault(r["positionId"], job(r["positionId"], r.get("positionName"), f"https://job.xiaohongshu.com/{rt}/position/{r['positionId']}", r.get("workplace"), r.get("publishTime"), kind, f"{r.get('jobProjectName') or ''} {r.get('duty') or ''} {r.get('qualification') or ''}"))
            if len(rows) < 100:
                break
    return list(out.values())


def pdd(s):
    b, out = "https://careers.pddglobalhr.com", []
    for path, kind, web in (("train/list", "intern", "intern"), ("list", "campus", "grad")):
        for p in range(1, 21):
            rows = (http("POST", f"{b}/api/careers/api/recruit/position/{path}", json={"page": p, "pageSize": 50, "t": None}, headers={"Referer": f"{b}/campus/{web}"}).json().get("result") or {}).get("list") or []
            out += [job(r["id"], r.get("name"), f"{b}/campus/{web}", (r.get("workLocationName") or "").strip("/"), day(r.get("releaseTime")), kind, f"{r.get('graduationYear') or ''}届 {r.get('recruitTypeName') or ''} {r.get('jobDuty') or ''}") for r in rows]
            if len(rows) < 50:
                break
    return out


def netease_games(s):
    """网易互娱：每个招聘项目一批岗位，项目名里写着哪一届。"""
    b, out = "https://campus.game.163.com", {}
    for x in http("GET", f"{b}/api/campuspc/hy/project/queryOpenList").json().get("data") or []:
        if "test" in x["projectName"].lower():
            continue
        for p in range(1, 11):
            rows = (http("GET", f"{b}/api/campuspc/position/getJobList?pageSize=100&currentPage={p}&projectId={x['projectId']}").json().get("data") or {}).get("list") or []
            for r in rows:
                kind = "intern" if "实习" in x["projectName"] + (r.get("positionName") or "") else "campus"
                out[r["id"]] = job(r["id"], r.get("positionName"), f"{b}/app/job/position?id={x['projectId']}", r.get("workPlaceName"), r.get("updateTime") if isinstance(r.get("updateTime"), str) else day(r.get("updateTime")), kind, f"{x['projectName']} {r.get('positionDescription') or ''} {r.get('positionRequirement') or ''}")
            if len(rows) < 100:
                break
    return list(out.values())


def sinosure(s):
    """中国信保：官网没有岗位列表，只发招聘公告，每篇公告当作一条。"""
    out = []
    for form, kind in (("0774abd1614e473f8cbc066cab972c2f", "intern"), ("357328ca1b054d1895a61e8fb0ce1c78", "campus")):
        for r in http("POST", "https://design-center.zhaopin.com/api/content/get-list", headers={"Referer": "https://sinosure.zhaopin.com/"}, json={"projectId": "d98b39937f36453f9432be3fc9b13038", "formId": form, "pageNo": 1, "pageSize": 50, "gidField": "", "keywords": ""}).json()["data"]["list"]:
            c = r.get("jsonContent") or {}
            out.append(job(r["contentId"], c.get("title"), "https://sinosure.zhaopin.com/", "全国", c.get("date") or r.get("createTime"), kind, (text(c.get("content")))[:6000]))
    return out


def kuaishou(s):
    b, out = "https://campus.kuaishou.cn/recruit/campus/e/api/v1", []
    proj = {x["code"]: x["name"] for x in (http("GET", f"{b}/dictionary/batch?types=recruitSubProject").json().get("result") or {}).get("recruitSubProject") or []}
    for p in range(1, 31):
        rows = (http("POST", f"{b}/open/positions/simple", json={"pageSize": 100, "pageNum": p}, headers={"Referer": "https://campus.kuaishou.cn/"}).json().get("result") or {}).get("list") or []
        for r in rows:
            pj = proj.get(r.get("recruitSubProjectCode"), "")
            kind = "intern" if r.get("positionNatureCode") == "intern" or "实习" in pj + (r.get("name") or "") else "campus"
            out.append(job(r["id"], r.get("name"), f"https://campus.kuaishou.cn/#/campus/job-info/{r['id']}", "、".join(x.get("name") or "" for x in r.get("workLocationDicts") or []), r.get("releaseTime"), kind, f"{pj} {r.get('description') or ''} {r.get('positionDemand') or ''}"))
        if len(rows) < 100:
            break
    return out


def iguopin(s):
    """国聘上的集团专页，company 是集团编号，包含下属公司。只取校招和实习。"""
    out = []
    for p in range(1, 21):
        rows = (http("POST", "https://gp-api.iguopin.com/api/jobs/v1/project-job", json={"page": p, "page_size": 100, "company_id_with_sub": s["company"], "nature": ["115xW5oQ", "11bTac9", "114Fay7E"]}, headers={"Referer": s["site"]}).json().get("data") or {}).get("list") or []
        for r in rows:
            kind = "intern" if "实习" in f"{r.get('nature_cn')}{r.get('recruitment_type_cn')}{r.get('job_name')}" else "campus"
            out.append(job(r["job_id"], r.get("job_name"), f"https://www.iguopin.com/job/detail?id={r['job_id']}", "、".join(x.get("area_cn") or "" for x in r.get("district_list") or []), r.get("start_time"), kind, f"{r.get('company_name') or ''} {r.get('contents') or ''}", r.get("end_time")))
        if len(rows) < 100:
            break
    return out


def icbc(s):
    """工商银行：官网只发招聘公告。R00301是校园招聘，R00303是实习生招聘。"""
    out, ok = [], False
    for typ, kind in (("R00303", "intern"), ("R00301", "campus")):
        d = http("POST", "https://job.icbc.com.cn/icbc/trmo/announ/qryAnnounList", json={"public": {"call_app": "F-TRM"}, "private": {"page": 1, "pageSize": 50, "projectType": typ}}).json()
        ok |= str(d.get("retCode")) == "0"
        for r in (d.get("data") or {}).get("dataList") or []:
            out.append(job(r["announId"], r.get("title"), "https://job.icbc.com.cn/pc/index.html", "全国", r.get("publishTime"), "intern" if "实习" in (r.get("title") or "") else kind, r.get("struName")))
    if not ok:
        raise RuntimeError("工行接口没有正常返回")
    return out


def natixis(s):
    j = http("POST", "https://recrutement.natixis.com/wp-json/bpce/v1/search/jobs", json={"lang": "en", "keyword": "", "tax_sector": "", "tax_contract": "", "tax_place": "", "tax_job": "", "tax_experience": "", "tax_degree": "", "tax_brands": "natixis-cib", "tax_department": "", "tax_city": "", "tax_country": "", "tax_channel": "", "jobcode": "", "tax_community_job": "", "external": True, "userID": "", "from": 0, "size": 500}).json().get("data") or {}
    out = []
    for r in j.get("items") or []:
        city = r.get("localisation")
        loc = f"{city if isinstance(city, str) else ' '.join(map(str, city or []))} {' '.join(r.get('brand') or [])}"  # 有的岗位只在brand里写了地区
        out.append(job(r["post_id"], r.get("title"), urljoin("https://recrutement.natixis.com", (r.get("link") or {}).get("url") or "/en/our-job-offers"), loc, r.get("date"), "intern" if "Internship" in (r.get("contract") or []) else "", r.get("description")))
    return out


def next_summer():
    """现在在招的是哪一年的暑期：9月起算下一年。"""
    now = time.gmtime()
    return now.tm_year + (now.tm_mon >= 9)


def summer_note():
    """多边银行的实习12月到次年5月接受申请、夏天入职，但岗位名不写暑期。这段时间发的都算当年暑期。"""
    return f"{next_summer()}年暑期实习项目" if time.gmtime().tm_mon in (12, 1, 2, 3, 4, 5) else ""


def csod(s):
    """Cornerstone 招聘站（世界银行集团）：令牌写在公开页面里，所有访客都一样，不用登录。"""
    page_ = http("GET", f"https://{s['corp']}.csod.com/ux/ats/careersite/{s['site']}/home?c={s['corp']}").text
    tok, api = re.search(r'"token"\s*:\s*"([^"]+)"', page_), re.search(r'"cloud"\s*:\s*"(https://[^"]+)"', page_)
    if not tok or not api:
        raise RuntimeError("页面里没有找到搜索用的令牌")
    day_ = lambda x: "{2}-{0:0>2}-{1:0>2}".format(*x.split("/")) if re.fullmatch(r"\d+/\d+/\d{4}", x or "") else ""
    out, n = [], 1
    while n <= 10:
        d = http("POST", api[1].rstrip("/") + "/rec-job-search/external/jobs", headers={"Authorization": "Bearer " + tok[1]},
                 json={"careerSiteId": s["site"], "careerSitePageId": s["site"], "pageNumber": n, "pageSize": 100, "cultureId": 1, "searchText": "", "cultureName": "en-US", "states": [], "countryCodes": [], "cities": [], "placeID": "", "radius": None, "postingsWithinDays": None, "customFieldCheckboxKeys": [], "customFieldDropdowns": [], "customFieldRadios": []}).json().get("data") or {}
        rows = d.get("requisitions") or []
        for r in rows:
            t = r.get("displayJobTitle") or ""
            intern = bool(re.search(r"\bintern(ship)?s?\b|pioneer", t, re.I))
            loc = " / ".join(", ".join(x for x in (l.get("city"), l.get("country")) if x) for l in r.get("locations") or [])
            out.append(job(r["requisitionId"], t, f"https://{s['corp']}.csod.com/ux/ats/careersite/{s['site']}/home/requisition/{r['requisitionId']}?c={s['corp']}", loc, day_(r.get("postingEffectiveDate")), "intern" if intern else "", f"{summer_note() if intern else ''} {r.get('externalDescription') or ''}", day_(r.get("postingExpirationDate"))))
        if len(rows) < 100:
            break
        n += 1
    return out


def sf_legacy(s):
    """SuccessFactors 旧版招聘站（新开发银行）：列表要用浏览器打开，详情可以直接读。"""
    web = f"https://{s['host']}/career?company={s['company']}"
    t = render(f"{web}&career_ns=job_listing_summary&navBarLevel=JOB_SEARCH")[0]
    found = {i: text(n) for h, n in re.findall(r'<a[^>]+class="jobTitle"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', t, re.S) for i in re.findall(r"career_job_req_id=(\d+)", h)}
    out = []
    for i, n in list(found.items())[:40]:
        u = f"{web}&career_ns=job_listing&navBarLevel=JOB_SEARCH&rcm_site_locale=en_US&career_job_req_id={i}&selected_lang=en_US"
        x = text(re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", http("GET", u, timeout=60).text))
        x = x[max(0, x.find("Closing on:")):][:6000]
        m, loc = re.search(r"Closing on:\s*([A-Z][a-z]{2})[a-z]*\s+(\d{1,2}),\s*(20\d\d)", x), re.search(r"Duty Station:\s*(.{2,60}?)\s*(?:Target Market|The New|$)", x)
        mon = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        intern = bool(re.search(r"\bintern(ship)?s?\b", n, re.I))
        out.append(job(i, n, u, loc[1] if loc else "", "", "intern" if intern else "", f"{summer_note() if intern else ''} {x}", f"{m[3]}-{mon.index(m[1]) + 1:02d}-{int(m[2]):02d}" if m and m[1] in mon else ""))
    if not out and "Career Opportunities" in t:
        raise NoneNow("招聘站能打开，目前没有职位")
    return out


def impactpool(s):
    """Impactpool：公开的国际组织岗位清单，用来补官网不让程序访问的机构（亚开行）。"""
    t, out = http("GET", f"https://www.impactpool.org/jobs/c/{s['list']}").text, []
    for b in re.split(r"(?=<div class='job'>)", t)[1:]:
        i, n = re.search(r'href="/jobs/(\d+)"', b), re.search(r"<h3[^>]*>(.*?)</h3>", b, re.S)
        if i and n:
            tags = [text(x) for x in re.findall(r"type='bodyEmphasis'>(.*?)</div>", b, re.S)]
            intern = bool(re.search(r"\bintern(ship)?s?\b", f"{text(n[1])} {' '.join(tags[2:])}", re.I))
            out.append(job(i[1], n[1], f"https://www.impactpool.org/jobs/{i[1]}", tags[1] if len(tags) > 1 else "", "", "intern" if intern else "", f"{summer_note() if intern else ''} {' '.join(tags[2:])}"))
    return out


def sf_jobs(s):
    """SuccessFactors 新版招聘站，岗位由接口返回。
    places：要查的国家或地区；cats：{栏目编号: summer 或 campus}，给把暑期实习、校招单独放一栏的公司用。
    """
    lang, out = s.get("locale", "en_GB"), {}

    def day_(x):  # 英式 31/01/2027，美式 1/31/27
        n = [int(v) for v in re.findall(r"\d+", x or "")]
        if len(n) != 3:
            return ""
        d, m = (n[1], n[0]) if lang == "en_US" else (n[0], n[1])
        return f"{n[2] + 2000 if n[2] < 100 else n[2]}-{m:02d}-{d:02d}"

    def ask(page, kw="", place="", cat=0):
        return http("POST", f"{s['base']}/services/recruiting/v1/jobs", json={"locale": lang, "pageNumber": page, "sortBy": "", "keywords": kw, "location": place, "facetFilters": {}, "brand": "", "skills": [], "categoryId": int(cat), "alertId": "", "rcmCandidateId": ""}).json()

    todo = [(dict(kw=kw, place=p), "", "") for p in s.get("places", []) for kw in ("intern", "graduate", "trainee", "2027")]
    todo += [(dict(cat=c), "intern" if k == "summer" else k, f"{next_summer()}年暑期实习项目" if k == "summer" else "") for c, k in s.get("cats", {}).items()]
    for q, kind, note in todo:
        for p in range(10):
            rows = ask(p, **q).get("jobSearchResult") or []
            for r in (x["response"] for x in rows):
                out[r["id"]] = job(r["id"], r.get("unifiedStandardTitle"), f"{s['base']}/job/{html.unescape(r.get('urlTitle') or 'job')}/{r['id']}-{lang}", " / ".join((r.get("jobLocationShort") or []) + (r.get("jobLocationCountry") or [])), day_(r.get("unifiedStandardStart")), kind, note, day_(r.get("unifiedStandardEnd")))
            if len(rows) < 10:
                break
    if not out and ask(0).get("totalJobs"):
        raise NoneNow("招聘站正常，没有实习或校招岗位")
    return list(out.values())


def avature(s):
    out = {}
    for q in ("hong kong", "intern hong kong", "intern china", "graduate shanghai"):
        t = http("GET", f"{s['base']}/SearchJobs/{quote(q)}").text
        for a in re.findall(r'<article class="article article--result.*?</article>', t, re.S):
            m = re.search(r'<a[^>]+href="([^"]*/JobDetail/[^"]*?/(\d+))"[^>]*>(.*?)</a>', a, re.S)
            loc = re.search(r'text__subtitle[^>]*>(.*?)</div>', a, re.S)
            if m:
                out[m[2]] = job(m[2], m[3], urljoin(s["base"], m[1]), loc[1] if loc else "")
    return list(out.values())


def google(s):
    out = {}
    for place, q in (("Hong Kong", ""), ("China", ""), ("China", "intern")):
        t = http("GET", f"https://www.google.com/about/careers/applications/jobs/results/?location={quote(place)}&q={q}").text
        for i, slug, title in re.findall(r'href="jobs/results/(\d+)-([^"?]+)[^"]*"[^>]*aria-label="Learn more about ([^"]+)"', t):
            out.setdefault(i, job(i, title, f"https://www.google.com/about/careers/applications/jobs/results/{i}-{slug}", place))
    return list(out.values())


def tupu(s):
    """图谱招聘站（西门子、埃森哲等）：岗位写在网页里，第一页是最新的15个，够用。"""
    out, ok = {}, False
    for typ, kind in (("INTERNSHIPRECRUITMENT", "intern"), ("CAMPUSRECRUITMENT", "campus")):
        t = http("GET", f"{s['base']}/position/index?recruitmentType={typ}").text
        ok |= bool(re.search(r"共\s*\d+\s*个职位", t))
        for b in re.split(r'(?=<div class="position-item event-vertical")', t)[1:]:
            i, n = re.search(r'pid="(\w+)"', b), re.search(r'<h4 class="title">.*?<span class="txt">(.*?)</span>', b, re.S)
            if not i or not n:
                continue
            tags = [text(x) for x in re.findall(r'<li class="ele[^"]*"\s*><span class="txt">(.*?)</span>', b, re.S)]
            loc = next((x.split("：", 1)[1] for x in tags if x.startswith("工作地点：")), tags[0] if tags else "")
            d = re.search(r"发布于:\s*([\d-]+)", b)
            u = f"{s['base']}/position/detail?positionId={i[1]}&recruitmentType={typ}"
            j = out[i[1]] = job(i[1], n[1], u, loc, d[1] if d else "", "intern" if "实习" in n[1] else kind)
            j["detail"] = u
    if not out and ok:
        raise NoneNow("实习和校招页面能打开，目前没有职位")
    return list(out.values())


def eploy(s):
    """Eploy 招聘站（OC&C）：所有职位在一页里。"""
    t, out, at = http("GET", f"{s['base']}/vacancies/vacancy-search-results.aspx").text, [], 0
    for m in re.finditer(r'aria-label="View information for ([^"]+)" href="(\d+)/([^"]+)"', t):
        b, at = t[at:m.start()], m.end()
        f = lambda k: text((re.findall(rf'data-id="div_content_VacV_{k}"[^>]*>(.*?)</div>', b, re.S) or [""])[-1])
        d = re.search(r"(\d{1,2})/(\d{1,2})/(20\d\d)", f("AdvertisingEndDate"))
        out.append(job(m[2], m[1], f"{s['base']}/vacancies/{m[2]}/{m[3]}", f("LocationID"), "", "", (re.findall(r'class="vsr-job__desc">(.*?)</div>', b, re.S) or [""])[-1], f"{d[3]}-{int(d[2]):02d}-{int(d[1]):02d}" if d else ""))
    return out


def careers_page(s):
    t = http("GET", f"{s['base']}/").text
    return [job(i, n, f"{s['base']}/jobs/{i}") for i, n in dict(re.findall(r'href="/jobs/([0-9a-f-]{36})"[^>]*>(.*?)</a>', t, re.S)).items()]


def tencent(s):
    out = {}
    for kw in ("实习", "intern", "2028", "校园招聘"):
        j = http("GET", "https://careers.tencent.com/tencentcareer/api/post/Query", params={"timestamp": int(time.time() * 1000), "keyword": kw, "pageIndex": 1, "pageSize": 100, "language": "zh-cn", "area": "cn"}).json()
        for r in (j.get("Data") or {}).get("Posts") or []:
            out[r["PostId"]] = job(r["PostId"], r.get("RecruitPostName"), f"https://careers.tencent.com/jobdesc.html?postId={r['PostId']}", f"{r.get('CountryName') or ''} {r.get('LocationName') or ''}", re.sub(r"[年月]", "-", (r.get("LastUpdateTime") or "")).replace("日", ""), "", r.get("Responsibility"))
    return list(out.values())


# ---------- 兜底 ----------
PAGE_KEEP = re.compile(r"intern|graduate|programme|application|apply|deadline|close|open|20(2[6-9])|实习|校招|招聘|申请|截止|開放|开放|應屆|应届|届", re.I)


STRONG = re.compile(r"20(27|28).{0,24}(实习|暑期|校园招聘|校招|intern|summer|graduate)|(实习|暑期|校园招聘|校招|intern|summer|graduate).{0,24}20(27|28)", re.I)
_chrome = threading.Semaphore(3)


def render(url):
    """靠脚本加载内容的网站，用浏览器打开再读。返回 (网页内容, 最终网址, 页面请求过的网址)。"""
    from playwright.sync_api import sync_playwright
    with _chrome, sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except Exception:
            b = p.chromium.launch()
        try:
            pg, seen = b.new_page(user_agent=UA["User-Agent"]), []
            pg.on("request", lambda r: seen.append(r.url))
            pg.goto(url, timeout=40000, wait_until="domcontentloaded")
            pg.wait_for_timeout(5000)
            return pg.content(), pg.url, seen
        finally:
            b.close()


def readable(t):
    t = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", t)
    lines = [text(x) for x in re.split(r"(?i)</(?:p|li|div|h\d|td|tr|section|a|span)>|<br\s*/?>", t)]
    return list(dict.fromkeys(x for x in lines if 4 < len(x) < 400 and PAGE_KEEP.search(x)))


def page(s):
    """没有岗位接口的网页：抽出和申请有关的句子，和上次对比。strict 表示这页内容杂，只留写明2027或2028的。"""
    if s.get("render"):
        t = render(s["url"])[0]
    else:
        r = http("GET", s["url"])
        if (r.encoding or "").lower() == "iso-8859-1":  # 网站没声明编码时，中文会读成乱码
            r.encoding = r.apparent_encoding
        t = r.text
    keep = readable(t)
    if not keep:
        raise RuntimeError("页面没有可读内容（可能需要浏览器）")
    lines = [x for x in keep if STRONG.search(x)] if s.get("strict") else keep
    return [dict(job("page", "项目页", s["url"], "", "", "page", " | ".join(lines)[:4000]), lines=lines)]


FEED = "https://raw.githubusercontent.com/"
JLQZ = "Accounting-Internship Admin-Internship AI-Internship Consulting-Internship Data-Internship Finance-Internship Marketing-Internship Operations-Internship Product-Manager-Internship Sales-Internship Securities-Internship Finance-Campus Consulting-Campus Data-Campus Product-Manager-Campus Operations-Campus Marketing-Campus Overseas-Students-Campus SOE-Campus Energy-Environment-Campus Automotive-Campus Supply-Chain-Campus".split()


def feed_jlqz():
    """锦鲤求职：国内岗位清单，每天更新，带官网链接和毕业年份。"""
    out, bad = {}, 0
    for n in JLQZ:
        try:
            d = http("GET", f"{FEED}jinliqiuzhi/2027-{n}/HEAD/jobs.json").json()
        except Exception:
            bad += 1
            continue
        for r in next((v for v in d.values() if isinstance(v, list)), []):
            if r.get("status") != "open":
                continue
            kind = {"intern": "intern", "campus": "campus"}.get(r.get("recruit_type"), "")
            g = r.get("graduation_years") or []
            jd = f"{r.get('graduation_requirement') or ''} {' '.join(f'{y}届' for y in g)} {r.get('major_requirement') or ''} {r.get('education_min') or ''}"
            j = job(r["id"], r["title"], r["url"], "、".join(r.get("cities") or []), r.get("posted_at") or r.get("first_seen_at"), kind, jd, r.get("deadline"))
            j["company"] = r.get("brand") or r.get("company")
            out[r["id"]] = j
    if bad > len(JLQZ) // 2:
        raise RuntimeError(f"{bad} 个清单读取失败")
    return list(out.values())


def feed_workopia():
    d = http("GET", f"{FEED}workopia/Hong-Kong-Graduate-Internship-Jobs/HEAD/.github/scripts/listings.json").json()
    return [dict(job(r["id"], r["title"], r["url"], r.get("location"), r.get("date_posted"), "", r.get("skills")), company=r["company_name"]) for r in d["listings"] if r.get("active")]


def feed_hkcw():
    """hk-career-watch：汇总香港雇主官网和 LinkedIn，带 JD 全文。文件较大，一天读一次。"""
    d = http("GET", f"{FEED}laier029/hk-career-watch/HEAD/jobs.json", timeout=180).json()
    return [dict(job(r["id"], r["title"], r["url"], r.get("location"), r.get("posted"), "", r.get("description"), r.get("deadline")), company=r["company"]) for r in d["jobs"] if r["state"] != "archived" and r.get("last_seen", "")[:10] >= time.strftime("%Y-%m-%d", time.gmtime(time.time() - 10 * 86400))]


def feed_econ():
    """经管实习直投雷达：人工核对过的官方入口，这里只取暑期实习条目。"""
    import sqlite3, tempfile, os
    f = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    f.write(http("GET", f"{FEED}iwdhbjce/final-project/HEAD/jobs.db", timeout=90).content)
    f.close()
    db = sqlite3.connect(f.name)
    db.row_factory = sqlite3.Row
    rows = db.execute("select * from jobs where job_type like '%暑期%'").fetchall()
    db.close()
    os.unlink(f.name)
    return [dict(job(r["job_id"], r["title"], r["apply_url"], r["city_str"], r["published"], "intern", r["requirement"], r["deadline"]), company=r["company"]) for r in rows]


FEEDS = {"feed_jlqz": (feed_jlqz, 6), "feed_workopia": (feed_workopia, 6), "feed_hkcw": (feed_hkcw, 24), "feed_econ": (feed_econ, 12)}
ADAPTERS = {f.__name__: f for f in (workday, greenhouse, lever, smartrecruiters, workable, oracle, successfactors, beisen, beisen_html, moka, feishu, hotjob, hotjob_wt, pingan, citics, cmbchina, cmbc, gtht, alibaba, meituan, xiaohongshu, pdd, netease_games, sinosure, kuaishou, iguopin, icbc, natixis, sf_jobs, csod, sf_legacy, impactpool, avature, google, tupu, eploy, careers_page, tencent, page)}
