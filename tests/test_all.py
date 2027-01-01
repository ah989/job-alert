import datetime as dt, email, json, os, subprocess, sys, tempfile, unittest
from email import policy
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tracker import discover as D, judge as J, main as M, news as N, relay as Y, sources as S
FX = Path(__file__).parent / "fixtures"
fx = lambda n: json.loads((FX / f"{n}.json").read_text("utf-8"))
P = json.loads((Path(__file__).resolve().parent.parent / "config/profile.json").read_text("utf-8"))
HKCO = dict(name="测试行", cat="1 金融", fit="高", star=True, loc="香港", feed=[], sources=[])
CNCO = dict(HKCO, loc="内地")


class R:
    def __init__(s, j=None, t=""): s.j, s.text, s.encoding = j, t, "utf-8"
    def json(s): return s.j


def fake(*seq):
    it = iter(seq)
    return mock.patch.object(S, "http", lambda *a, **k: next(it))


class Grad(unittest.TestCase):
    def ck(s, t, g): return J.grad_check(t, J.ym(*g.split("-")), 4)[0]
    def test_windows(s):
        for t, g, want in [
            ("面向2028届硕士", "2027-12", "ok"), ("面向2028届硕士", "2027-09", "ok"), ("面向2027届毕业生", "2027-09", "edge"), ("面向2026届", "2027-09", "no"),
            ("2026年1月至2027年9月的硕士应届毕业生", "2027-09", "ok"), ("毕业时间为2026年9月至2027年7月", "2027-12", "no"),
            ("graduating between December 2027 and July 2028", "2027-12", "ok"), ("graduating in 2028", "2027-12", "edge"),
            ("graduating between September 2025 and July 2026", "2027-09", "no"), ("27/28届", "2027-12", "ok"), ("2027届及以后在校生", "2027-12", "ok"),
            ("Good communication skills", "2027-12", "unknown"), ("Graduate Program 2027", "2027-09", "unknown")]:
            s.assertEqual(s.ck(t, g), want, t)
    def test_deadline(s):
        s.assertEqual(J.deadline("Applications close on 31 January 2027, 11pm"), "2027-01-31")
        s.assertEqual(J.deadline("Application Deadline: January 4, 2027"), "2027-01-04")
        s.assertEqual(J.deadline("网申截止时间：2027年3月5日"), "2027-03-05")


class Level(unittest.TestCase):
    def lv(s, t, jd="", loc="Hong Kong", kind="", co=HKCO, month=1):
        return J.judge(S.job("1", t, "u", loc, "", kind, jd), co, P, month)["level"]
    def test_levels(s):
        s.assertEqual(s.lv("2027 Summer Analyst - Risk"), "now")
        s.assertEqual(s.lv("2026 Summer Analyst - Risk"), "store")
        s.assertEqual(s.lv("2028 Summer Analyst - Risk"), "store")
        s.assertEqual(s.lv("Off-Cycle Internship - Corporate Finance"), "store")
        s.assertEqual(s.lv("2027 Summer Analyst - Risk", loc="London"), "store")
        s.assertEqual(s.lv("Research Intern"), "digest")
        s.assertEqual(s.lv("Research Intern", "6 months, 5 days per week"), "store")
        s.assertEqual(s.lv("2027 Summer Internship, Kitchen"), "store")
        s.assertEqual(s.lv("PhD Quant Research Summer Intern 2027"), "store")
        s.assertEqual(s.lv("2028届暑期实习生-投资研究", loc="上海", kind="intern", co=CNCO), "now")
        s.assertEqual(s.lv("2027届暑期实习生-投资研究", "2027年7月前毕业", loc="上海", kind="intern", co=CNCO), "store")
        s.assertEqual(s.lv("数据分析实习生", "2028届 可转正", loc="北京", kind="intern", co=CNCO, month=12), "digest")
        s.assertEqual(s.lv("数据分析实习生", "2028届 可转正", loc="北京", kind="intern", co=CNCO, month=3), "now")
        s.assertEqual(s.lv("数据分析实习生", "", loc="北京", kind="intern", co=CNCO), "store")
        s.assertEqual(s.lv("2027 Summer Internship Programme"), "store")  # 没有方向：交给第一层
    def test_program_signal(s):
        pg = lambda t, jd="", loc="Hong Kong", kind="", co=HKCO: J.judge(S.job("1", t, "u", loc, "", kind, jd), co, P, 1)["program"]
        s.assertEqual(pg("2027 Summer Internship Programme"), ("summer", "2027"))
        s.assertEqual(pg("2028届暑期实习生-前台", loc="上海", kind="intern", co=CNCO), ("summer", "2027"))
        s.assertIsNone(pg("2027届暑期实习生", loc="上海", kind="intern", co=CNCO))      # 上一轮的
        s.assertIsNone(pg("2028 Summer Analyst")); s.assertIsNone(pg("Winter Intern 2027")); s.assertIsNone(pg("2027 Summer Analyst", loc="London"))
        s.assertEqual(pg("2028 Graduate Programme"), ("fulltime", "2028")); s.assertEqual(pg("管培生", "面向2028届", loc="深圳", kind="campus", co=CNCO), ("fulltime", "2028"))
    def test_intern_2027_without_the_word_summer(s):
        pg = lambda t, jd="", loc="上海", kind="intern", co=CNCO: J.judge(S.job("1", t, "u", loc, "", kind, jd), co, P, 1)["program"]
        s.assertEqual(pg("2027校招_M+实习，27/28届"), ("summer", "2027")); s.assertEqual(pg("Data Intern - 2027"), ("summer", "2027")); s.assertEqual(pg("Shell Assessed Internship Programme 2027 - China"), ("summer", "2027"))
        for t in ("2027 Spring Engineer Intern", "2027届实习生", "数据实习生", "2027寒假实习生", "2027 Internship (6 months)", "Actuarial Intern (Jul - Dec 2027)", "Actuarial Intern (2027 2H Internship)", "冲压顶岗实习生-2027"): s.assertIsNone(pg(t), t)
        s.assertIsNone(pg("Data Intern - 2027", "graduating between September 2025 and July 2026"))
    def test_offcycle_only_where_asked(s):
        t = "2027 | APEJ | Beijing | Investment Banking | Off-Cycle Internship"; v = lambda co: J.judge(S.job("1", t, "u", "Beijing, China"), co, P, 1)
        s.assertEqual(v(CNCO)["level"], "store"); x = v(dict(CNCO, offcycle=1)); s.assertEqual((x["level"], x["season"], x["program"]), ("now", "Off-Cycle", None))
    def test_directions(s):
        d = lambda t: J.judge(S.job("1", t, "u", "Hong Kong"), HKCO, P, 1)["dirs"]
        s.assertIn("电商", d("E-commerce Intern")); s.assertIn("风控", d("Market Risk Intern")); s.assertIn("期权与交易", d("Options Trading Intern")); s.assertIn("期权与交易", d("衍生品业务实习生"))
        s.assertIn("金融分析与投研", d("行业研究实习生")); s.assertEqual(d("Kitchen Intern"), [])
        s.assertEqual(s.lv("2028 Graduate Analyst Program - Banking", "graduating between September 2027 and July 2028"), "now")
        s.assertEqual(s.lv("投资经理助理（校招）", "面向2028届", loc="深圳", kind="campus", co=CNCO), "now")
        s.assertEqual(s.lv("投资经理助理（校招）", "面向2027届", loc="深圳", kind="campus", co=CNCO), "digest")
    def test_student(s):
        st = lambda t, k="": J.is_student(S.job(1, t, "u", "", "", k))
        s.assertTrue(st("Management Trainee Programme")); s.assertFalse(st("Senior Manager, Graduate Recruitment")); s.assertFalse(st("Internal Audit Manager"))
        s.assertFalse(st("International Sales Director"))


class Adapters(unittest.TestCase):
    def ok(s, rows, n=1):
        s.assertGreaterEqual(len(rows), n)
        for r in rows: s.assertTrue(r["id"] and r["title"] and r["url"].startswith("http"), r)
        return rows
    def test_real_samples(s):
        e = R({"Data": []}); h0 = R({"data": {}})
        with fake(R(fx("beisen")), e): r = s.ok(S.beisen({"base": "https://cicc.zhiye.com"}), 3); s.assertEqual(r[0]["loc"], "北京市"); s.assertEqual(r[0]["kind"], "intern")
        with fake(R(fx("hotjob")), h0): r = s.ok(S.hotjob({"host": "wecruit.hotjob.cn", "su": "SUx"}), 3); s.assertEqual(r[0]["loc"], "香港")
        with fake(R(fx("moka"))): s.ok(S.moka({"path": "campus-recruitment", "org": "jsfund", "site": 44330}))
        with fake(R(fx("cmbchina"))): s.ok(S.cmbchina({"rt": "x"}), 3)
        with fake(R(fx("cmbc"))): r = s.ok(S.cmbc({}), 3); s.assertTrue(r[0]["loc"])
        with mock.patch.object(S, "_citics_batches", lambda: dict(interns="58", summerInterns="60", headquarters="63")), fake(*[R({"errorCode": 0, "positionList": []})] * 1, R(fx("citics")), *[R({"errorCode": 0, "positionList": []})] * 3):
            r = s.ok(S.citics({})); s.assertEqual(r[0]["kind"], "intern"); s.assertTrue(r[0]["url"].endswith("/headquarters/interns"))
        with fake(R(fx("pingan")), R(fx("pingan"))): s.ok(S.pingan({}), 3)
    def test_documented_shapes(s):
        wd = R({"jobPostings": [{"title": "2027 Summer Analyst", "externalPath": "/job/Hong-Kong/2027-Summer-Analyst_R1", "locationsText": "2 Locations", "bulletFields": ["R1"]}]})
        with fake(wd, wd, wd, wd): r = s.ok(S.workday({"host": "a.wd3.myworkdayjobs.com", "tenant": "a", "board": "Ext"})); s.assertEqual(len(r), 1); s.assertTrue(J.HK.search(r[0]["loc"].replace("-", " ")))
        with fake(R({"jobs": [{"id": 1, "title": "Trading Intern", "absolute_url": "https://x", "location": {"name": "Hong Kong"}, "content": "&lt;p&gt;Class of 2028&lt;/p&gt;"}]})): r = s.ok(S.greenhouse({"board": "x"})); s.assertEqual(r[0]["jd"], "Class of 2028")
        with fake(R([{"id": "a", "text": "Intern", "hostedUrl": "https://x", "categories": {"location": "HK"}, "createdAt": 1790000000000}])): s.ok(S.lever({"board": "x"}))
        o = R({"items": [{"requisitionList": [{"Id": "9", "Title": "Summer Analyst", "PrimaryLocation": "Hong Kong", "PostedDate": "2026-12-01"}]}]})
        with fake(o, o, o): s.ok(S.oracle({"host": "h", "site": "CX_1"}))
        f = R({"data": {"job_post_list": [{"id": "7", "title": "数据分析实习生", "city_list": [{"name": "深圳"}], "recruit_type": {"name": "实习"}, "publish_time": 1790000000000}]}})
        with fake(R({"data": {"token": "t="}}), f): r = s.ok(S.feishu({"host": "x.jobs.feishu.cn", "path": "campus"})); s.assertEqual(r[0]["kind"], "intern")
        sf = R(t='<tr class="data-row"><td><a href="/job/HK-Summer-Intern/1366730466/" class="jobTitle-link">Summer Intern</a><span class="jobLocation">Hong Kong</span></td></tr>')
        with fake(sf, sf, sf): r = s.ok(S.successfactors({"base": "https://careers.x.org"})); s.assertEqual(r[0]["id"], "1366730466")

        tile = R(t='<li class="job-tile job-id-9"><a class="jobTitle-link x" href="/job/HK-Intern/144/"> Intern </a><span aria-describedby="j-section-location-value">Location</span><div id="j-section-location-value">Hong Kong</div></li>')
        with fake(tile, tile, tile): r = s.ok(S.successfactors({"base": "https://careers.x.com"})); s.assertEqual((r[0]["id"], r[0]["loc"]), ("144", "Hong Kong"))
    def test_direct_sites(s):
        """逐家接的官网接口：字段名按2026年12月真实返回写。"""
        e = lambda *k: R({k[0]: ({k[1]: []} if len(k) > 1 else [])})
        with fake(R({"data": {"list": [{"jobUnionId": "1", "name": "供给策略实习生", "cityList": [{"name": "北京市"}], "refreshTime": 1798000000000, "jobDuty": "x"}]}}), e("data", "list")): r = s.ok(S.meituan({})); s.assertEqual((r[0]["kind"], r[0]["loc"]), ("intern", "北京市"))
        with fake(R({"data": {"list": [{"positionId": 9, "positionName": "招聘HR实习生", "workplace": "上海市", "publishTime": "2026-12-26"}]}}), e("data", "list")): s.assertEqual(s.ok(S.xiaohongshu({}))[0]["kind"], "intern")
        with fake(R({"result": {"list": [{"id": "a", "name": "HR实习生", "workLocationName": "上海市", "graduationYear": "2027", "releaseTime": 1786869350000}]}}), e("result", "list")): s.assertIn("2027届", s.ok(S.pdd({}))[0]["jd"])
        with fake(R({"data": [{"projectId": 104, "projectName": "网易互娱2028届实习生项目"}, {"projectId": 74, "projectName": "测试test"}]}), R({"data": {"list": [{"id": 5, "positionName": "游戏项目管理", "workPlaceName": "杭州"}]}})): r = s.ok(S.netease_games({})); s.assertEqual((len(r), r[0]["kind"]), (1, "intern")); s.assertIn("2028届", r[0]["jd"])
        with fake(R({"result": {"recruitSubProject": [{"code": "9", "name": "2027实习生"}]}}), R({"result": {"list": [{"id": 1, "name": "财务分析专员", "recruitSubProjectCode": "9", "workLocationDicts": [{"name": "北京"}], "releaseTime": "2026-03-06 20:21:50"}]}})): r = s.ok(S.kuaishou({})); s.assertEqual((r[0]["kind"], r[0]["loc"], r[0]["posted"]), ("intern", "北京", "2026-03-06"))
        with fake(R({"data": {"list": [{"job_id": "1", "job_name": "客服岗", "nature_cn": "校招", "district_list": [{"area_cn": "福建"}], "end_time": "2027-01-15 00:00:00"}]}})): r = s.ok(S.iguopin({"company": "1", "site": "https://x"})); s.assertEqual((r[0]["kind"], r[0]["deadline"]), ("campus", "2027-01-15"))
        with fake(R({"retCode": "0", "data": {"dataList": []}}), R({"retCode": "0", "data": {"dataList": [{"announId": "7", "title": "中国工商银行2027年度校园招聘启事", "publishTime": "2026-09-04 09:23:40"}]}})): s.assertEqual(s.ok(S.icbc({}))[0]["kind"], "campus")
        x = R({"jobSearchResult": [{"response": {"id": "61046", "unifiedStandardTitle": "Markets Intern Hong Kong 2027", "urlTitle": "Markets-Intern-Hong-Kong-2027", "jobLocationShort": ["Central, HKG "], "jobLocationCountry": ["Hong Kong"], "unifiedStandardStart": "09/12/2026", "unifiedStandardEnd": "31/01/2027"}}]})
        with fake(x, x, x, x): r = s.ok(S.sf_jobs({"base": "https://j", "places": ["Hong Kong"]})); s.assertEqual((r[0]["posted"], r[0]["deadline"]), ("2026-12-09", "2027-01-31"))
        a = R(t='<article class="article article--result"><h3><a class="link" href="https://b/careers/JobDetail/Analyst-Intern/46600"> Analyst Intern </a></h3><div class="article__header__text__subtitle"><span>Hong Kong</span></div></article>')
        with fake(a, a, a, a): r = s.ok(S.avature({"base": "https://b/careers"})); s.assertEqual((r[0]["id"], r[0]["loc"]), ("46600", "Hong Kong"))
        g = R(t='<ul class=""><li class="list-li"><span title="研究岗" class="con">研究岗</span></li><li class="list-li"><span title="研究所" class="con"></span></li><li class="list-li"><span title="硕士" class="con"></span></li><li><span title="1" class="con"></span></li><li><span title="上海" class="con"></span></li><a data-job_id=\'70\'></a><li class="job-description-li">x</li></ul>')
        with fake(R(t="没有符合条件的职位"), g): r = s.ok(S.gtht({})); s.assertEqual((r[0]["id"], r[0]["loc"], r[0]["kind"]), ("70", "上海", "campus"))
    def test_sf_categories(s):
        """亚投行：暑期实习单独一栏，岗位名不写暑期；日期是美式。"""
        c = dict(base="https://j", locale="en_US", cats={"1": "summer", "2": "campus"})
        row = lambda i, n: R({"jobSearchResult": [{"response": {"id": i, "unifiedStandardTitle": n, "urlTitle": "x", "jobLocationShort": ["Beijing, China "], "unifiedStandardStart": "12/28/26", "unifiedStandardEnd": "2/14/27"}}]})
        with fake(row("1", "Corporate Internship - Treasury Analysis"), row("2", "[Graduate Program] Investment Analyst")), mock.patch.object(S.time, "gmtime", lambda *a: mock.Mock(tm_year=2027, tm_mon=1)): r = s.ok(S.sf_jobs(c), 2)
        s.assertEqual([(x["kind"], x["posted"], x["deadline"]) for x in r], [("intern", "2026-12-28", "2027-02-14"), ("campus", "2026-12-28", "2027-02-14")]); s.assertTrue(r[0]["url"].endswith("/1-en_US"))
        v = J.judge(r[0], CNCO, P, 1); s.assertEqual((v["program"], v["level"]), (("summer", "2027"), "now"))
        with fake(R({"totalJobs": 0}), R({"totalJobs": 0}), R({"totalJobs": 12})), s.assertRaises(S.NoneNow): S.sf_jobs(c)
    def test_development_banks(s):
        """世行、亚开行、新开发银行：岗位名不写暑期，地点多在海外。"""
        jan = lambda m=1: mock.patch.object(S.time, "gmtime", lambda *a: mock.Mock(tm_year=2027, tm_mon=m)); co = dict(HKCO, loc="海外", anywhere=1)
        pg = R(t='csod.context={"token":"abc","cloud":"https://us.api.csod.com/"}')
        rq = lambda i, n, c: dict(requisitionId=i, displayJobTitle=n, postingEffectiveDate="1/15/2027", postingExpirationDate="2/17/2027", locations=[dict(city=c, country="US")], externalDescription="x")
        with jan(), fake(pg, R({"data": {"requisitions": [rq(1, "WBG Pioneer - Treasury Operations", "Washington, DC"), rq(2, "Principal Country Officer", "Lagos")]}})): r = s.ok(S.csod(dict(corp="w", site=1)), 2)
        s.assertEqual([r[0][k] for k in ("kind", "posted", "deadline")], ["intern", "2027-01-15", "2027-02-17"]); s.assertFalse(J.is_student(r[1]))
        v = J.judge(r[0], co, P, 1); s.assertEqual((v["place"], v["program"]), ("海外", ("summer", "2027"))); s.assertEqual(J.judge(r[0], HKCO, P, 1)["level"], "store")
        with fake(R(t="<p>改版了</p>")), s.assertRaises(RuntimeError): S.csod(dict(corp="w", site=1))
        li = '<a class="jobTitle" href="/career?career%5fns=job%5flisting&amp;career_job_req_id=1921&amp;x=1" autofocus="">Intern</a>'
        with jan(), mock.patch.object(S, "render", lambda u: (li, u, [])), fake(R(t="Closing on: June 30, 2027 at 11:59pm Duty Station: Shanghai, China Target Market: Global")): r = s.ok(S.sf_legacy(dict(host="h", company="n")))
        s.assertEqual([r[0][k] for k in ("id", "loc", "deadline", "kind")], ["1921", "Shanghai, China", "2027-06-30", "intern"]); s.assertEqual(J.judge(r[0], co, P, 1)["program"], ("summer", "2027"))
        b = R(t="<div class='job'><a href=\"/jobs/9\"><h3 class='x'>Intern, Private Sector Operations</h3><div type='bodyEmphasis'>ADB</div><div type='bodyEmphasis'>Manila</div><div type='bodyEmphasis'>Internship</div></a></div>")
        with jan(2), fake(b): r = s.ok(S.impactpool(dict(list="x"))); s.assertEqual((r[0]["loc"], r[0]["kind"]), ("Manila", "intern")); s.assertEqual(J.judge(r[0], co, P, 2)["program"], ("summer", "2027"))
        with jan(8), fake(b): s.assertIsNone(J.judge(S.impactpool(dict(list="x"))[0], co, P, 8)["program"])      # 秋季那一轮不算暑期
    def test_tupu_and_eploy(s):
        t = R(t='<div>共1个职位</div><div class="position-item event-vertical" pid="6b33"><h4 class="title"><span class="icons"></span> <span class="txt">市场实习生</span></h4><ul><li class="ele " ><span class="txt">工作地点：广东省-深圳</span></li></ul><div class="time">发布于: 2026-12-28</div></div>')
        none = R(t="<div>共0个职位</div>")
        with fake(t, none): r = s.ok(S.tupu({"base": "https://x/siemens"})); s.assertEqual([r[0][k] for k in ("id", "loc", "posted", "kind")], ["6b33", "广东省-深圳", "2026-12-28", "intern"]); s.assertIn("positionId=6b33", r[0]["detail"])
        with fake(none, none), s.assertRaises(S.NoneNow): S.tupu({"base": "https://x/siemens"})
        row = lambda i, n, l, e: f'<div data-id="div_content_VacV_LocationID" class="content"><span>{l}</span></div><div data-id="div_content_VacV_AdvertisingEndDate" class="content"><span>{e}</span></div><div class="vsr-job__desc">JD</div><a aria-label="View information for {n}" href="{i}/a.html">More</a>'
        with fake(R(t=row(1, "Summer Intern", "Hong Kong", "04/01/2027") + row(2, "Manager", "London", "Not Specified"))): r = s.ok(S.eploy({"base": "https://c"}), 2)
        s.assertEqual([(x["loc"], x["deadline"]) for x in r], [("Hong Kong", "2027-01-04"), ("London", "")])
    def test_moka_location(s):
        m = lambda l: R({"code": 0, "data": {"jobs": [{"id": "1", "title": "Intern", "locations": [l]}]}})   # 海外站返回原文，不加密
        with fake(m({"country": "中国", "provinceName": "香港", "cityName": "香港"})): r = S.moka({"host": "hire-r1.mokahr.com", "path": "social-recruitment", "org": "x", "site": 1})
        s.assertEqual(r[0]["loc"], "中国 香港"); s.assertTrue(r[0]["url"].startswith("https://hire-r1.mokahr.com/")); s.assertEqual(J.judge(r[0], HKCO, P, 1)["place"], "香港")
    def test_beisen_html(s):
        c = dict(base="https://x.zhiye.com", intern="/Intern", campus="/Campus")
        none = R(t='<table><tr class="title"><td>职位名称</td><td>工作地点</td></tr></table>')
        tb = R(t='<!--<tr><td>旧</td></tr>--><table><tr class="title"><td>职位名称</td><td title="类型">类型</td><td>工作地点</td><td>发布时间</td></tr><tr><td><a title="研究实习生" href="/zpdetail/12">研究…</a></td><td>投资</td><td title="上海市">上海</td><td>2026-12-01</td></tr></table><a href="/Intern/?PageIndex=2" class="next">下一页</a>')
        with fake(tb, none, none): r = s.ok(S.beisen_html(c))
        s.assertEqual([r[0][k] for k in ("title", "loc", "posted", "kind", "url", "detail")], ["研究实习生", "上海市", "2026-12-01", "intern", "https://x.zhiye.com/zpdetail/12", "https://x.zhiye.com/zpdetail/12"])
        li = R(t='<h1 class="zwlbt"><span>职位名称</span><span>工作地点</span></h1><ul><li><h1 class="zwlblit"><span class="a">管培生（2028届）</span><span title="深圳市">深圳</span></h1><a jobadid="7">申请</a><div class="zwmsr">负责研究</div></li></ul>')
        with fake(none, li): r = s.ok(S.beisen_html(c)); s.assertEqual((r[0]["id"], r[0]["loc"], r[0]["kind"], r[0]["jd"]), ("7", "深圳市", "campus", "负责研究"))
        with fake(none, none), s.assertRaises(S.NoneNow): S.beisen_html(c)
        nav = R(t='<a href="/Portal/Login">登录</a><a href="/xz?class=2">校园招聘</a><a href="/sx?class=3">实习生招聘</a>'); got = []
        with mock.patch.object(S, "http", lambda m, u, **k: got.append(u) or (nav if u.endswith("/") else none)), s.assertRaises(S.NoneNow): S.beisen_html({"base": "https://x.zhiye.com"})
        s.assertEqual(got, ["https://x.zhiye.com/", "https://x.zhiye.com/sx?class=3", "https://x.zhiye.com/xz?class=2"])
        with fake(R(t="<p>改版了</p>"), R(t="<p>改版了</p>")): s.assertEqual(S.beisen_html(c), [])      # 认不出版式：算失败，不算暂无
    def test_none_now(s):
        e, w = R({"Data": []}), R({"jobPostings": [], "total": 0})
        with fake(e, e, R({"Data": [{}], "Count": 5})), s.assertRaises(S.NoneNow): S.beisen({"base": "https://x"})
        with fake(e, e, e): s.assertEqual(S.beisen({"base": "https://x"}), [])
        with fake(w, w, w, w, R({"total": 9})), s.assertRaises(S.NoneNow): S.workday({"host": "a", "tenant": "a", "board": "b"})
        with fake(w, w, w, w, w): s.assertEqual(S.workday({"host": "a", "tenant": "a", "board": "b"}), [])
        with fake(R({"code": 703002, "msg": "未找到对应的官网"})), s.assertRaises(RuntimeError): S.moka({"path": "x", "org": "x", "site": 1})


class Discover(unittest.TestCase):
    def test_parse(s):
        for u, t in [("https://pimco.wd1.myworkdayjobs.com/en-US/pimco-careers/job/x", "workday"), ("https://pimco.wd1.myworkdayjobs.com/wday/cxs/pimco/pimco-careers/jobs", "workday"), ("https://boards.greenhouse.io/embed/job_board/js?for=abc", "greenhouse"), ("https://sinosure.zhiye.com/custom/x", "beisen"),
                     ("https://app-tc.mokahr.com/campus-recruitment/webankhr/18005#/", "moka"), ("https://wecruit.hotjob.cn/SU6114cab40dcad4106ffc953b/pb/index.html", "hotjob"), ("https://nio.jobs.feishu.cn/campus/position", "feishu"), ("https://x.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/", "oracle")]:
            s.assertEqual(D.parse(u)["type"], t, u)
        for u in ("https://portal-oss.zhiye.com/1/a.html", "https://www.google.com", "https://apply.workable.com/j/ABC"): s.assertIsNone(D.parse(u))
    def site(s, pages):
        def h(m, u, **k):
            if u not in pages: raise RuntimeError("404")
            r = R(t=pages[u]); r.url, r.encoding, r.apparent_encoding = u, "utf-8", "utf-8"; return r
        return mock.patch.object(S, "http", h)
    def test_follow_links(s):
        pages = {"https://www.a.com": '<a href="/about/join">加入我们</a><a href="/news">新闻</a>', "https://www.a.com/about/join": '<a href="https://a.zhiye.com/campus">校园招聘</a>'}
        with s.site(pages), mock.patch.dict(S.ADAPTERS, beisen=lambda c: [1]): c, why = D.find("甲", ["https://www.a.com"])
        s.assertEqual(c, dict(type="beisen", base="https://a.zhiye.com"))
    def test_dead_system_falls_back_to_page(s):
        pages = {"https://www.b.com": '<a href="https://b.zhiye.com/">校园招聘</a><p>2027年暑期实习生招聘公告</p><p>2026年暑期实习生招聘公告</p>'}
        with s.site(pages), mock.patch.dict(S.ADAPTERS, beisen=lambda c: []), mock.patch.object(S, "render", side_effect=RuntimeError): c, why = D.find("乙", ["https://www.b.com"])
        s.assertEqual((c["type"], c["strict"]), ("page", 1))
    def test_strict_page(s):
        r = R(t="<p>关于我们 招聘</p><p>2027年实习生招聘公告</p><p>2025年实习生招聘公告</p>")
        with fake(r): s.assertEqual(S.page({"url": "u", "strict": 1})[0]["lines"], ["2027年实习生招聘公告"])
        s.assertTrue(J.OPEN_PAGE.search("中国银行股份有限公司2027年实习生招聘公告")); s.assertFalse(J.OPEN_PAGE.search("2027届暑期实习生名单公示"))


class News(unittest.TestCase):
    CO = [dict(HKCO, name="中信证券", feed=["中信证券"]), dict(HKCO, name="工商银行", feed=["工商银行"]), dict(HKCO, name="甲资本", star=False, feed=["资本", "甲资本"]), dict(HKCO, name="中证指数公司", feed=["中证指数公司"])]
    def run_(s, rows, st=None, key="news_dufe", now=dt.datetime(2027, 3, 10)):
        st = st if st is not None else {"news_ready": [key]}; pr = {}
        return N.absorb(key, rows, st, N.matcher(s.CO), pr, now), pr, st
    def test_real_samples(s):
        with fake(R(fx("news_dufe"))): r = N.dufe(); s.assertTrue(len(r) >= 10 and all(x[0] and x[1] for x in r))
        with fake(R(t=fx("news_ruc")["html"])): r = N.ruc(); s.assertTrue(len(r) >= 5); s.assertTrue(any("mp.weixin" in x[2] for x in r))
    def test_match(s):
        f = N.matcher(s.CO); nm = lambda t: [c["name"] for c in f(t)]
        s.assertEqual(sorted(nm("暑期实习同步更新！中信证券、中国工商银行北京分行、中证指数等")), ["中信证券", "中证指数公司", "工商银行"]); s.assertEqual(nm("中粮资本实习生"), []); s.assertEqual(nm("国投泰康信托"), [])
    def test_program_opens(s):
        out, pr, _ = s.run_([(1, "中信证券股份有限公司上海分公司 2027年暑期实习招聘简章", "https://u", "2027-03-09", "中信证券")])
        s.assertTrue(out[0]["hot"]); s.assertEqual(pr["中信证券|summer"]["state"], "open"); s.assertEqual(pr["中信证券|summer"]["alerted"], "")
        out, pr, _ = s.run_([(2, "2027届暑期实习生补录 中信证券", "https://u", "2027-03-09", "")]); s.assertEqual(pr, {}); s.assertFalse(out[0]["now"])
    def test_article_with_many_companies(s):
        out, pr, st = s.run_([(3, "暑期实习日常实习同步更新！中信证券、工商银行等实习招聘信息（3.9）", "https://mp.weixin.qq.com/s/x", "2027-03-09", "")])
        s.assertTrue(out[0]["now"]); s.assertEqual(pr, {}); s.assertEqual(len(out[0]["companies"]), 2)
        s.assertEqual(s.run_([(3, "暑期实习日常实习同步更新！中信证券、工商银行等", "https://mp.weixin.qq.com/s/x", "2027-03-09", "")], st)[0], [])   # 不重复
    def test_first_run_and_old(s):
        out, _, _ = s.run_([(4, "工商银行2027年暑期实习", "u", "2027-03-05", ""), (5, "工商银行2026年暑期实习", "u", "2026-06-05", "")], {})
        s.assertEqual(len(out), 1); s.assertFalse(out[0]["now"])


class Flow(unittest.TestCase):
    """从头跑多轮：第一次、项目开放、相关岗位、没变化、项目页更新、批量开放、邮件失败后重发。"""
    def setUp(s):
        from aiosmtpd.controller import Controller
        s.box = box = []
        class H:
            async def handle_DATA(self, server, session, env):
                box.append(email.message_from_bytes(env.content, policy=policy.default)); return "250 OK"
        s.c = Controller(H(), hostname="127.0.0.1", port=8925); s.c.start()
        s.d = Path(tempfile.mkdtemp()); (s.d / "config").mkdir()
        cos = [dict(HKCO, name="甲银行", feed=["甲银行", "ABC Bank"], sources=[{"type": "greenhouse", "board": "abc"}]), dict(HKCO, name="乙公司", feed=["乙公司"], sources=[{"type": "page", "url": "https://y"}]), dict(HKCO, name="丙基金", feed=["丙基金"], sources=[])]
        seed = lambda st, e="", dl="": dict(state=st, expect=e, last="上一轮记录" if e else "", window="", deadline=dl, note="", url="https://seed")
        soon = (dt.date.today() + dt.timedelta(3)).isoformat()
        (s.d / "config/programs.json").write_text(json.dumps({"甲银行": seed("wait"), "乙公司": seed("wait"), "丙基金": seed("wait", soon), "丁已开": seed("open", dl="2099-01-01")}))
        (s.d / "config/companies.json").write_text(json.dumps(cos)); (s.d / "config/profile.json").write_text(json.dumps(P))
        s.p = [mock.patch.object(M, n, s.d / v) for n, v in dict(ROOT="", JOBS="data/jobs.json", STATE="data/state.json", REJ="data/rejected.json", PROG="data/programs.json").items()]
        s.p.append(mock.patch.dict(os.environ, MAIL_USER="me@x.com", MAIL_APP_PASSWORD="", MAIL_TO="", SMTP_HOST="127.0.0.1", SMTP_PORT="8925", GITHUB_REPOSITORY="u/r"))
        [x.start() for x in s.p]
        s.jobs, s.lines = [S.job(1, "Internal Audit Manager", "https://a/1", "Hong Kong")], ["Applications will open in Q1 2027"]
    def tearDown(s): [x.stop() for x in s.p]; s.c.stop()
    def go(s, *a, feed=()):
        pg = lambda x: [dict(S.job("page-1", "x", "https://y", kind="page"), lines=list(s.lines))]
        def gh(x):
            if not s.jobs: raise S.NoneNow("空")
            return [dict(j) for j in s.jobs]
        with mock.patch.dict(S.ADAPTERS, greenhouse=gh, page=pg), mock.patch.dict(S.FEEDS, {"feed_t": (lambda: [dict(S.job(70, "Teller", "https://l/0", "Hong Kong"), company="abc bank"), *feed], 6)}, clear=True), mock.patch.dict(N.SITES, {k: v for k, v in N.SITES.items() if k == "news_t"}, clear=True):
            return M.main(["--all", *a])
    def body(s, i=-1): return s.box[i].get_body(("plain",)).get_content()
    def prog(s, n, k="summer"): return json.loads((s.d / "data/programs.json").read_text())[f"{n}|{k}"]
    def test_flow(s):
        n = lambda: len(s.box)
        s.assertEqual(s.go(), 0); s.assertEqual(n(), 1)                                      # 第一次：一封汇总
        b = s.body(); s.assertIn("丁已开", b); s.assertIn("丙基金", b); s.assertIn("快到上一轮的开放时间", b); s.assertIn("STATUS.md", b)
        s.jobs.append(S.job(2, "2027 Summer Internship Programme", "https://a/2", "Hong Kong", jd="graduating between December 2027 and July 2028. Application deadline: 30 March 2027"))
        s.go(); s.assertEqual(n(), 2); s.assertIn("暑期实习开了：甲银行", s.box[-1]["Subject"]); s.assertIn("你符合", s.body()); s.assertIn("2027-03-30", s.body())
        s.assertEqual(s.prog("甲银行")["state"], "open")
        s.jobs.append(S.job(3, "2027 Summer Analyst - HR", "https://a/3", "Hong Kong")); s.go(); s.assertEqual(n(), 2)   # 同一项目多一个无关岗位：不再提醒
        s.jobs.append(S.job(4, "2027 Summer Analyst - Options Trading", "https://a/4", "Hong Kong")); s.go()
        s.assertEqual(n(), 3); s.assertIn("相关岗位1个", s.box[-1]["Subject"]); s.assertIn("期权与交易", s.body())           # 第二层
        s.go(); s.assertEqual(n(), 3)                                                          # 没变化：不发
        s.lines.append("Our office has moved to Central"); s.go(); s.assertIn("项目页有更新：乙公司", s.box[-1]["Subject"]); s.assertEqual(s.prog("乙公司")["state"], "wait")
        s.lines.append("Applications are now open for Summer 2027"); s.go(); s.assertIn("暑期实习开了：乙公司", s.box[-1]["Subject"])
        k = n(); s.go(feed=[dict(S.job(71, "2027 Summer Intern Program", "https://l/1", "Hong Kong"), company="丙基金")]); s.assertEqual(n(), k + 1); s.assertIn("丙基金", s.box[-1]["Subject"])
        k = n(); s.jobs += [S.job(100 + i, f"2028 Graduate Programme - Dept {i}", f"https://a/{i}", "Hong Kong") for i in range(3)]; s.go()
        s.assertEqual(n(), k + 1); s.assertIn("全职开了：甲银行", s.box[-1]["Subject"])
        art = [(9, "暑期实习同步更新！甲银行等实习招聘信息", "https://mp.weixin.qq.com/s/abc", dt.date.today().isoformat(), "")]
        with mock.patch.dict(N.SITES, {"news_t": (lambda: art[:0] or [(8, "旧闻", "u", "2020-01-01", "")], "人大财金公众号")}): s.go()
        with mock.patch.dict(N.SITES, {"news_t": (lambda: art, "人大财金公众号")}): k = n(); s.go()
        s.assertEqual(n(), k + 1); s.assertIn("公众号有新公告：甲银行", s.box[-1]["Subject"]); s.assertIn("mp.weixin.qq.com/s/abc", s.body())
        s.jobs.append(S.job(200, "2027 Summer Internship - Data", "https://a/200", "Hong Kong"))
        with mock.patch.dict(os.environ, SMTP_PORT="1"): s.assertEqual(s.go(), 1)              # 邮件失败：报错但不丢
        k = n(); s.assertEqual(s.go(), 0); s.assertEqual(n(), k + 1); s.assertIn("Internship - Data", s.body())
        md = (s.d / "data/STATUS.md").read_text(); s.assertIn("甲银行", md); s.assertIn("### 开着", md); s.assertIn("甲银行", (s.d / "data/programs.csv").read_text("utf-8-sig"))
    def test_burst(s):
        for _ in range(6): s.go()
        k = len(s.box); s.jobs += [S.job(300 + i, f"Intern, Team {i}", f"https://a/{i}", "Hong Kong") for i in range(10)]; s.go()
        s.assertEqual(len(s.box), k + 1); s.assertIn("一次新增10个实习岗位", s.body())
    def test_grouping(s):
        """同一个网站排队，不同网站同时抓。"""
        got = []
        with mock.patch.object(M, "run_group", lambda ts: got.append([x[0] for x in ts]) or []):
            list(M.fetch_all([("a", dict(type="page", url="https://x.com/1"), []), ("b", dict(type="page", url="https://x.com/2"), []), ("c", dict(type="page", url="https://y.com/"), []), ("d", dict(type="moka", host="app.mokahr.com"), []), ("e", dict(type="moka", host="hire-r1.mokahr.com"), [])]))
        s.assertEqual(sorted(got), [["a", "b"], ["c"], ["d", "e"]])
    def test_rate_limit(s):
        """对方返回429：按要求的时间等再试；同一网站连续3家都被限，就不再打扰它。重点公司排在前面。"""
        class A:
            def __init__(a, code): a.status_code, a.headers = code, {"Retry-After": "7"}
            def raise_for_status(a):
                if a.status_code >= 400: raise S.requests.HTTPError("429", response=a)
        slept, codes = [], iter([429, 200]); sess = mock.Mock(); sess.request = lambda *a, **k: A(next(codes))
        with mock.patch.object(S._tl, "s", sess, create=True), mock.patch.object(S.time, "sleep", slept.append): s.assertEqual(S.http("GET", "https://x").status_code, 200)
        s.assertEqual(slept[0], 7)
        n = []; sess.request = lambda *a, **k: n.append(1) or type("B", (A,), {})(429)
        with mock.patch.object(S._tl, "s", sess, create=True), mock.patch.object(A, "__init__", lambda a, c: a.__dict__.update(status_code=c, headers={})), s.assertRaises(S.requests.HTTPError): S.http("GET", "https://x")
        s.assertEqual(len(n), 1)                                                                # 没说等多久：不硬试
        calls = []
        def f(src): calls.append(src["n"]); raise S.requests.HTTPError("429", response=A(429))
        with mock.patch.object(M, "fetch", f): out = M.run_group([(n, dict(type="workday", n=n), [dict(star=n == 4)]) for n in range(6)])
        s.assertEqual(calls, [4, 0, 1]); s.assertEqual(len(out), 6); s.assertIn("太频繁", out[-1][4])
    def test_busy_source_retries_next_round(s):
        """限流：不算失败，下一轮就再试；一天都没成功才算失败；恢复后清掉标记。"""
        P0, key, st = json.loads((s.d / "config/profile.json").read_text()), "greenhouse:abc", lambda: json.loads((s.d / "data/state.json").read_text())
        cos = json.loads((s.d / "config/companies.json").read_text())
        with mock.patch.object(M, "run_group", lambda ts: [(k, src, c, [], "HTTPError 429 429 Client Error") if k == key else (k, src, c, M.fetch(src), None) for k, src, c in ts]): s.go()
        v = st()["sources"][key]; s.assertEqual(v["fails"], 0); s.assertTrue(v["busy"]); s.assertIn("被限流1个", s.body())
        now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None); s.assertIn(key, [x[0] for x in M.plan(cos, st(), now, dict(P0, star_every_minutes=600), False)])
        old = st(); old["sources"][key]["busy"] = (now - dt.timedelta(days=2)).isoformat(timespec="seconds"); (s.d / "data/state.json").write_text(json.dumps(old))
        with mock.patch.object(M, "run_group", lambda ts: [(k, src, c, [], "HTTPError 429 429 Client Error") if k == key else (k, src, c, M.fetch(src), None) for k, src, c in ts]): s.go()
        s.assertEqual(st()["sources"][key]["fails"], 1)
        s.go(); s.assertNotIn("busy", st()["sources"][key]); s.assertEqual(st()["sources"][key]["fails"], 0)
    def test_mac_relay(s):
        """Mac 送来的结果：照常提醒，不再去抓网站；同一份不重复用；太旧就改回直接抓。"""
        key, now = "greenhouse:abc", lambda h=0: (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(hours=h)).isoformat(timespec="seconds")
        job = lambda i, t: S.job(i, t, f"https://a/{i}", "Hong Kong", jd="graduating between December 2027 and July 2028")
        def give(at, *rows): (s.d / "relay.json").write_text(json.dumps({key: dict(at=at, rows=list(rows), none="")}))
        base, hit = job(1, "Internal Audit Manager"), []
        with mock.patch.object(M, "RELAY", s.d / "relay.json"), mock.patch.dict(S.ADAPTERS, page=lambda x: [dict(S.job("p", "x", "https://y", kind="page"), lines=list(s.lines))], greenhouse=lambda x: hit.append(1) or [dict(base)]), \
             mock.patch.dict(S.FEEDS, {}, clear=True), mock.patch.dict(N.SITES, {}, clear=True):
            give(now(0.5), base); M.main([]); self_n = len(s.box)
            give(now(), base, job(2, "2027 Summer Internship Programme")); M.main([])
            s.assertEqual(hit, []); s.assertEqual(len(s.box), self_n + 1); s.assertIn("暑期实习开了：甲银行", s.box[-1]["Subject"]); s.assertIn("你符合", s.body())
            st = json.loads((s.d / "data/state.json").read_text()); P1, cos = json.loads((s.d / "config/profile.json").read_text()), json.loads((s.d / "config/companies.json").read_text())
            r = json.loads((s.d / "relay.json").read_text()); late = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(minutes=40)
            s.assertNotIn(key, [x[0] for x in M.plan(cos, st, late, P1, False, r)])            # 用过了，Mac 还在线：不打扰网站
            r[key]["at"] = now(9); s.assertIn(key, [x[0] for x in M.plan(cos, st, late, P1, False, r)]); s.assertNotIn(key, r)      # Mac 离线：直接抓
    def test_relay_upload_fails(s):
        """传不上去：结果先存在本机，不重抓；6小时后弹一次通知，一天内不重复；恢复后清掉。"""
        shown, hit = [], []
        cos = json.loads((s.d / "config/companies.json").read_text()); cos[0]["sources"] = [dict(type="workday", host="a.wd1.myworkdayjobs.com", tenant="a", board="b")]; (s.d / "config/companies.json").write_text(json.dumps(cos))
        bad = subprocess.CalledProcessError(128, "git", stderr="fatal: could not read Username")
        st = lambda: json.loads((s.d / "mac/state.json").read_text())
        def go(err=None):
            with mock.patch.object(M, "ROOT", s.d), mock.patch.object(Y, "HOME", s.d / "mac"), mock.patch.object(Y, "git", lambda *a, **k: ""), mock.patch.object(Y, "push", side_effect=err) as up, \
                 mock.patch.object(Y.subprocess, "run", lambda c, **k: shown.append(c[0])), mock.patch.dict(S.ADAPTERS, workday=lambda x: hit.append(1) or [S.job(1, "Audit Manager", "https://a", "Hong Kong")]): Y.main([])
            return up
        go(bad); s.assertEqual(shown, []); s.assertTrue(st()["push_fail"]); s.assertEqual(len(json.loads((s.d / "mac/relay.json").read_text())), 1)
        go(bad); s.assertEqual(len(hit), 1)                                                     # 没到时间不重抓
        x = st(); x["push_fail"] = "2026-12-01T00:00:00"; (s.d / "mac/state.json").write_text(json.dumps(x))
        go(bad); go(bad); s.assertEqual(shown, ["osascript"])
        s.assertTrue(go().called); s.assertNotIn("push_fail", st()); s.assertEqual(len(hit), 1)
    def test_digest_says_mac_is_silent(s):
        """Mac 一天没送来结果，汇总里要写出来；限流的公司合成一行。"""
        s.go(); f = s.d / "data/state.json"; x = json.loads(f.read_text()); x["mac_seen"] = "2026-12-26T08:01:00"
        x["sources"]["workday:x"] = dict(fails=5, error="对方限流，一直没轮到", companies=["戊银行"], last_try="2099-01-01T00:00:00", ready=True); f.write_text(json.dumps(x))
        s.go("--digest"); b = s.body(); s.assertIn("Mac 补抓从12-26 08:01", b); s.assertIn("超过一天没查到（对方限流）1家：戊银行", b); s.assertNotIn("一直没轮到", b)
    def test_relay_picks_sources(s):
        C = json.loads((Path(__file__).resolve().parent.parent / "config/companies.json").read_text("utf-8")); x = [(c["name"], q) for c in C for q in c["sources"] if Y.mine(q)]
        s.assertIn("亚投行 AIIB", [n for n, _ in x]); s.assertEqual({q["type"] for _, q in x}, {"workday", "sf_jobs"}); s.assertNotIn("渣打中国", [n for n, _ in x])
    def test_relay_push(s):
        """只推结果和启动用的工作流到 mac 分支，不碰代码；JD只留判断要用的句子。"""
        g = lambda d, *a: subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout.strip()
        up, me = s.d / "up.git", s.d / "me"; subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(up)], check=True); subprocess.run(["git", "init", "-q", "-b", "main", str(me)], check=True)
        g(me, "config", "user.name", "t"); g(me, "config", "user.email", "t@t"); g(me, "remote", "add", "origin", str(up)); (me / "a").write_text("1"); g(me, "add", "a"); g(me, "commit", "-qm", "x"); g(me, "push", "-q", "origin", "main")
        src = Path(__file__).resolve().parent.parent / "mac_helper/mac.yml"; (me / "mac_helper").mkdir(); (me / "mac_helper/mac.yml").write_text(src.read_text("utf-8"), "utf-8")
        with mock.patch.object(M, "ROOT", me): Y.push({"k": 1}); Y.push({"k": "二"})
        s.assertEqual(g(up, "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", "mac").split(), [".github/workflows/mac.yml", "relay.json"]); s.assertEqual(g(up, "show", "mac:.github/workflows/mac.yml"), src.read_text("utf-8").strip()); s.assertEqual(json.loads(g(up, "show", "mac:relay.json")), {"k": "二"}); s.assertEqual(g(up, "rev-list", "--count", "mac"), "1"); s.assertEqual(g(up, "ls-tree", "--name-only", "main"), "a")
        long = "About us. " * 80 + "You are graduating between December 2027 and July 2028. " + "We value teamwork. " * 80
        x = Y.excerpt(long); s.assertLess(len(x), 400); s.assertEqual(J.grad_check(x, J.ym(2027, 12), 4), J.grad_check(long, J.ym(2027, 12), 4))
    def test_first_scan_is_quiet(s):
        s.jobs.append(S.job(2, "2027 Summer Internship Programme", "https://a/2", "Hong Kong")); s.go(); s.assertEqual(len(s.box), 1)
        s.assertNotIn("开了：", s.box[0]["Subject"]); s.assertIn("甲银行", s.body()); s.assertEqual(s.prog("甲银行")["state"], "open")
    def test_empty_channel_then_opens(s):
        """频道一开始是空的（接口正常），之后开了，要马上提醒，不能当成第一次扫描。"""
        s.jobs = []; s.go(); st = json.loads((s.d / "data/state.json").read_text())["sources"]["greenhouse:abc"]
        s.assertEqual((st["fails"], st["ready"]), (0, True))
        s.jobs = [S.job(2, "2027 Summer Internship Programme", "https://a/2", "Hong Kong")]; s.go()
        s.assertIn("暑期实习开了：甲银行", s.box[-1]["Subject"])


if __name__ == "__main__":
    unittest.main()
