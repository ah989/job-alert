"""判断层：这个岗位是不是学生岗、是暑期还是全职、毕业时间对不对得上、该不该马上提醒。

两条线用两个毕业时间（见 config/profile.json）：
  暑期实习按 intern_grad，全职按 fulltime_grad。
"""
import re

MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
INF = 10 ** 6
ym = lambda y, m: int(y) * 12 + int(m) - 1
show = lambda k: "不限" if abs(k) >= INF else f"{k // 12}年{k % 12 + 1}月"

INTERN = re.compile(r"\bintern(s|ship|ships)?\b|summer (analyst|associate)|summer (student )?program|placement|实习|實習|暑期|见习", re.I)
FULL = re.compile(r"graduate (program|scheme|trainee|analyst|associate|development|engineer|rotation)|\b(new|recent|fresh) grad|(full.?time|campus) (analyst|recruit|hire)|analyst (development )?program|management trainee|management associate|early career|\bMT\b|trainee|校招|校园招聘|管培|培训生|应届|應屆|(?:20)?2[6-9]\s*届", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|vp|avp|vice president|director|head of|principal|lead|manager)\b|高级|资深|总监|经理(?!助理)|负责人", re.I)
SUMMER = re.compile(r"summer|暑期|暑假|夏季|\b(jun[e]?|may)\b.{0,25}\b(aug(ust)?|sep(tember)?)\b", re.I)
OFFSEASON = re.compile(r"off.?cycle|winter|spring|autumn|\bfall\b|co-?op|part.?time|sandwich|\bjan\w*\b.{0,14}\bjun\w*\b|[12]h ?20\d\d|(6|12|six|twelve).month|寒假|冬季|春季|日常|长期|兼职", re.I)
OFF_JD = re.compile(r"\b(\d|three|four|five) (?:to \d )?(?:full )?(?:working )?days? (?:per|a|each) week|immediate(ly)? (start|available|joiner)|available immediately|at least (3|4|5|6|three|four|six) months|(6|six|12|twelve)[- ]months?|每周(?:至少)?\s*\d|尽快到岗|立即到岗|连续实习", re.I)
CONVERT = re.compile(r"28\s*届|2028\s*届|转正|留用|return offer", re.I)
PHD = re.compile(r"\bph\.?d\b|\bMBA\b|博士|undergraduate intern", re.I)
CN_CITY = "北京|上海|深圳|广州|杭州|南京|苏州|成都|武汉|西安|重庆|天津|宁波|厦门|青岛|合肥|长沙|郑州|无锡|东莞|佛山|珠海|济南|福州|大连|沈阳|全国|中国|大陆|内地|广东|浙江|江苏"
CN = re.compile(CN_CITY + r"|china|shanghai|beijing|shenzhen|guangzhou|hangzhou|suzhou|chengdu|nanjing|wuhan|\bcn\b|\bchn\b", re.I)
HK = re.compile(r"hong ?kong|香港|\bhk\b|\bhkg\b|kowloon|九龙|central, hk|quarry bay|kwun tong|wan chai", re.I)
VISA = re.compile(r"(?:sponsorship is not|not (?:be )?(?:able to |provide |offer |sponsor)[^.]{0,40}(?:sponsor|visa)|unable to (?:provide |offer )?[^.]{0,30}sponsor|no (?:visa )?sponsorship|not require (?:visa )?sponsorship|cannot (?:provide |offer )?sponsor|(?:valid|permanent|legal|have the) [^.]{0,25}right to work|eligible to work in|legally (?:authori[sz]ed|entitled|eligible) to work|must (?:have|hold|possess)[^.]{0,40}(?:work permit|work visa|right to work))", re.I)
MY = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*(?:\d{1,2}(?:st|nd|rd|th)?,?\s*)?(20[23]\d)\b", re.I)


def windows(t):
    """从 JD 里读毕业时间要求，返回 [(起, 止)]，单位是月。读不到返回空。"""
    out = []
    # 中文：2027年9月-2028年8月 毕业
    for m in re.finditer(r"(20\d\d)\s*[年./-]\s*(\d{1,2})\s*月?(?:\s*\d{1,2}\s*日)?\s*(?:-|–|—|~|～|至|到|及|与)+\s*(20\d\d)\s*[年./-]\s*(\d{1,2})", t):
        near = t[max(0, m.start() - 45):m.end() + 45]
        if re.search(r"毕业|届|畢業", near) and 1 <= int(m[2]) <= 12 and 1 <= int(m[4]) <= 12:
            out.append((ym(m[1], m[2]), ym(m[3], m[4])))
    # 中文：2028届、27/28届、2027届及以后。N 届 = 前一年9月到当年8月
    for m in re.finditer(r"(?<!\d)((?:(?:20)?2[5-9]\s*(?:届|年)?\s*(?:/|、|,|，|-|至|~|及|和|与|或)?\s*){1,4})届(\s*(?:及|或)?(?:以后|之后|以上|后))?", t):
        ys = sorted({2000 + int(y[-2:]) for y in re.findall(r"(?:20)?2[5-9]", m[1])})
        if ys:
            out.append((ym(ys[0] - 1, 9), INF if m[2] else ym(ys[-1], 8)))
    # 英文：graduating between Dec 2027 and Jul 2028 / class of 2028 / graduate by Aug 2028
    for m in re.finditer(r"graduat|class of|completion of (?:your|their) (?:degree|studies)|expected to complete", t, re.I):
        if re.match(r"graduate (program|scheme|trainee|analyst)", t[m.start():m.start() + 20], re.I):
            continue
        ctx = re.split(r"(?<=[a-z\d)])\.\s+(?=[A-Z])|[•*;]", t[m.start():m.start() + 150])[0]
        d = [ym(y, MON[a[:3].lower()]) for a, y in MY.findall(ctx)]
        if len(d) >= 2:
            out.append((min(d), max(d)))
        elif len(d) == 1:
            if re.search(r"\b(by|before|prior to|no later than|until)\b", ctx, re.I):
                out.append((-INF, d[0]))
            elif re.search(r"\b(after|from|onwards|or later)\b", ctx, re.I):
                out.append((d[0], INF))
            else:
                out.append((d[0], d[0]))
        else:
            y = [int(v) for v in re.findall(r"\b(202[6-9])\b", ctx[:90])]
            if y:
                out.append((ym(min(y), 1), ym(max(y), 12)))
    return list(dict.fromkeys(w for w in out if w[0] <= w[1]))


def grad_check(t, target, edge):
    """返回 (ok / edge / no / unknown, 给人看的说明)"""
    w = windows(t)
    if not w:
        return "unknown", "JD没写清毕业时间"
    if any(a <= target <= b for a, b in w):
        a, b = next(x for x in w if x[0] <= target <= x[1])
        return "ok", f"要求{show(a)}到{show(b)}，你符合"
    a, b = min(w, key=lambda x: min(abs(x[0] - target), abs(x[1] - target)))
    gap = a - target if target < a else target - b
    s = f"要求{show(a)}到{show(b)}，你{'早' if target < a else '晚'}{gap}个月"
    return ("edge", s + "，可以问HR") if gap <= edge else ("no", s)


def deadline(t):
    for m in re.finditer(r"(deadline|clos(?:e|es|ing)|apply by|截止|截至)", t, re.I):
        c = t[max(0, m.start() - 30):m.end() + 60]
        z = re.search(r"(20\d\d)\s*[年/-]\s*(\d{1,2})\s*[月/-]\s*(\d{1,2})", c)
        if z:
            return f"{z[1]}-{int(z[2]):02d}-{int(z[3]):02d}"
        z = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Z][a-z]{2})[a-z]*,?\s+(20\d\d)", c)
        if z and z[2].lower() in MON:
            return f"{z[3]}-{MON[z[2].lower()]:02d}-{int(z[1]):02d}"
        z = re.search(r"\b([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)", c)
        if z and z[1].lower() in MON:
            return f"{z[3]}-{MON[z[1].lower()]:02d}-{int(z[2]):02d}"
    return ""


PROG_JD = re.compile(r"(summer|暑期|暑假)[^。.;；]{0,14}2027|2027[^。.;；]{0,14}(summer|暑期|暑假)", re.I)


def cohort(full, t):
    """全职项目属于哪一届：2028届、2028 Graduate Programme 等，读不到返回 0"""
    ys = [2000 + int(y) for m in re.findall(r"((?:(?:20)?2[5-9]\s*(?:/|、|,|，|-|和|及)?\s*){1,3})届", full) for y in re.findall(r"(?:20)?(2[5-9])", m)]
    ys += [int(y) for y in re.findall(r"\b(202[6-9])\b", t)]
    return max(ys) if ys else 0


OPEN_PAGE = re.compile(r"2027\s*年.{0,14}(实习|暑期)|2028\s*届.{0,14}(实习|暑期)|summer.{0,14}2027|2027.{0,6}summer|(now|are|is) (now )?open|apply now|open for application|applications? open(ed)?\b|application period|正式启动|开放申请|开始申请|网申开启|现已开放|接受申請|开始报名", re.I)
CLOSED_PAGE = re.compile(r"(is|are|has|have|now) (been |now )?closed|stay tuned|已截止|已结束|will open|coming soon", re.I)


HALF = re.compile(r"\b[12]\s*h\b|\bh[12]\b|\bjul\w*\s*(?:-|–|to)\s*dec|顶岗|春节|寒假", re.I)


def named_year(t, year):
    """岗位名写了“Intern 2027”但没写暑期，又不是春招、寒假、半年这类。"""
    return bool(INTERN.search(t) and re.search(rf"(?<!\d){year}(?!\d|\s*届)", t) and not SUMMER.search(t) and not OFFSEASON.search(t) and not HALF.search(t))


def is_student(j):
    t = j["title"]
    if j["kind"] == "page":
        return True
    if INTERN.search(t) or j["kind"] == "intern":
        return True
    if j["kind"] == "campus":
        return True
    return bool(FULL.search(t)) and not SENIOR.search(re.sub(r"management trainee", "", t, flags=re.I))


def judge(j, co, P, month):
    """返回要写进岗位库的判断结果。level: now=马上提醒, digest=每日汇总, store=只存档"""
    t, jd = j["title"], j.get("jd") or ""
    full = f"{t} {jd}"
    if j["kind"] == "page":
        return dict(type="page", season="", grad="", grad_ok="unknown", visa="", fit=co["fit"], dirs=[], level="store", why="项目页更新", place=co["loc"], program=None, counted=False)
    r = dict(season="", grad="", grad_ok="unknown", visa="JD提到要有工作权或不担保签证" if VISA.search(jd) else "", why="", program=None, counted=False)
    r["type"] = "intern" if (INTERN.search(t) or j["kind"] == "intern") else "fulltime"
    hk, cn = bool(HK.search(f"{j['loc']} {t}")), bool(CN.search(f"{j['loc']} {t}"))
    r["place"] = "香港" if hk else "内地" if cn else "" if j["loc"].strip() else co["loc"]
    if not r["place"] and co.get("anywhere"):
        r["place"] = "海外"  # 多边银行总部在国外，你点名要看
    # 第二层用：岗位名属于你选的哪几个方向
    # “Summer Analyst”是通用叫法，不算数据分析方向，先去掉再看
    core = re.sub(r"\b(summer|graduate|full.?time|campus) (analyst|associate)s?\b|\banalyst (development )?program(me)?\b|summer internship", " ", t, flags=re.I)
    r["dirs"] = [k for k, w in P["directions"].items() if re.search(w, core, re.I)]
    r["fit"] = "低" if not r["dirs"] else "中" if re.search(P["low_words"], t, re.I) else "高"
    done = lambda lv, why: dict(r, level=lv, why=why)
    if not r["place"]:
        return done("store", f"地点不在香港或内地：{j['loc'][:40]}")
    if PHD.search(t) and not re.search("硕|master", t, re.I):
        return done("store", "只招博士、MBA或本科生")
    target = P["intern_grad"] if r["type"] == "intern" else P["fulltime_grad"]
    r["grad_ok"], r["grad"] = grad_check(full, ym(*target.split("-")), P["edge_months"])
    if r["type"] == "intern":
        ys = [int(a or b) for a, b in re.findall(r"(20\d\d)\s*年?\s*(?:summer|暑期|暑假)|summer\s*(?:of\s*)?(20\d\d)", t, re.I)]
        if ys and P["summer_year"] not in ys:
            return done("store", f"是{ys[0]}年的暑期")
        r["counted"] = True
        if "届" in full and cohort(full, "") == P["summer_year"] and not re.search("以后|及以上", full):
            return done("store", f"只招{P['summer_year']}届，是上一轮的实习")
        if SUMMER.search(t) or (SUMMER.search(jd) and not OFFSEASON.search(t)):
            r["season"] = "暑期"
        elif OFFSEASON.search(t):
            r["season"] = "非暑期"
        elif CONVERT.search(full):
            r["season"] = "可转正"
        elif OFF_JD.search(jd):
            r["season"] = "非暑期"
        else:
            r["season"] = "没写明"
        # 第一层用：这条岗位能不能证明“暑期项目开了”。和方向无关，只看是不是今年暑期、毕业时间有没有明显不符
        if r["grad_ok"] != "no" and r["season"] == "暑期" and (SUMMER.search(t) or PROG_JD.search(jd)):
            r["program"] = ("summer", str(P["summer_year"]))
        # 有些公司不写“暑期”两个字，只写“Intern 2027”“2027校招 M+实习”，也算这一年的项目
        elif r["grad_ok"] != "no" and r["season"] in ("没写明", "可转正", "非暑期") and named_year(t, P["summer_year"]) and not OFF_JD.search(jd):
            r["program"], r["season"] = ("summer", str(P["summer_year"])), f"{P['summer_year']}年"
        if r["season"] == "非暑期" and co.get("offcycle") and re.search(r"off.?cycle", t, re.I):
            r["season"] = "Off-Cycle"  # 你点名要看 Off-Cycle 的公司
        if r["season"] == "非暑期":
            return done("store", "不是暑期实习")
        if r["season"] == "没写明" and (r["place"] == "内地" or r["grad_ok"] == "no"):
            return done("store", "内地日常实习")
    else:
        r["counted"] = True
        c = cohort(full, t)
        if c and r["grad_ok"] != "no":
            r["program"] = ("fulltime", str(c))
    if r["grad_ok"] == "no":
        return done("store", r["grad"])
    if r["fit"] == "低":
        return done("store", "不在你选的方向")
    if r["season"] == "没写明":
        return done("digest" if r["fit"] == "高" else "store", "没写是不是暑期")
    if r["season"] == "可转正" and month not in P["mainland_summer_months"]:
        return done("digest" if r["fit"] == "高" else "store", "可转正，但现在发的多是学期中的实习")
    if r["grad_ok"] == "edge":
        return done("digest", "毕业时间差一点")
    if r["type"] == "fulltime" and r["grad_ok"] == "unknown":
        return done("now" if co["star"] and r["fit"] == "高" and FULL.search(t) else "digest", "全职，毕业时间待确认")
    if r["type"] == "fulltime" and (y := re.findall(r"\b(20\d\d)\b", t)) and max(map(int, y)) < P["summer_year"]:
        return done("store", "往年的全职项目")
    if r["fit"] != "高":
        return done("digest", "偏技术，看看是否合适")
    return done("now", "符合" if r["grad_ok"] == "ok" else "方向符合，毕业时间待确认")
