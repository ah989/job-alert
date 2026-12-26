"""自动找官网入口：给还盯不到的公司，从官网出发找到招聘系统，试抓成功才写进 config/companies.json。

python -m tracker.discover              处理所有还没有入口的公司
python -m tracker.discover --star       只处理重点公司
python -m tracker.discover --name 光大   只处理名字里有“光大”的
"""
import argparse, concurrent.futures as cf, html, json, os, re
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from . import sources as S

ROOT = Path(os.environ.get("JT_ROOT") or Path(__file__).resolve().parent.parent)
LINK = re.compile(r"career|join.?us|recruit|campus|intern|student|graduate|early|vacanc|jobs?\b|talent|招聘|招贤|校园|实习|加入我们|人才|诚聘|人力资源|公告", re.I)
ATS = re.compile(r"https?://[^\s\"'<>\\)]*(?:myworkdayjobs\.com|greenhouse\.io|jobs\.lever\.co|smartrecruiters\.com|apply\.workable\.com|oraclecloud\.com/hcmUI|zhiye\.com|mokahr\.com|jobs\.feishu\.cn|hotjob\.cn)[^\s\"'<>\\)]*", re.I)


def parse(u):
    """从网址认出招聘系统，返回可以直接抓取的配置。"""
    u = html.unescape(u).replace("\\/", "/")
    s = urlsplit(u)
    h, p = s.netloc.lower(), [x for x in s.path.split("/") if x]
    if "myworkdayjobs.com" in h:
        if p[:2] == ["wday", "cxs"] and len(p) > 3:
            return dict(type="workday", host=h, tenant=p[2], board=p[3])
        q = [x for x in p if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", x)]
        return dict(type="workday", host=h, tenant=h.split(".")[0], board=q[0]) if q and q[0] != "wday" else None
    if h.endswith("greenhouse.io"):
        m = re.search(r"[?&]for=([\w-]+)", u) or re.search(r"/v1/boards/([\w-]+)", u)
        b = m[1] if m else p[0] if p and p[0] not in ("embed", "v1") else ""
        return dict(type="greenhouse", board=b) if b else None
    if h == "jobs.lever.co" and p:
        return dict(type="lever", board=p[0])
    if h.endswith("smartrecruiters.com") and p and h.split(".")[0] in ("jobs", "careers"):
        return dict(type="smartrecruiters", board=p[0])
    if h == "apply.workable.com" and p and p[0] not in ("j", "api"):
        return dict(type="workable", board=p[0])
    if h.endswith("oraclecloud.com") and (m := re.search(r"/sites/([^/?#]+)", u)):
        return dict(type="oracle", host=h, site=m[1])
    if h.endswith(".zhiye.com") and h.split(".")[0] not in ("www", "portal-oss", "static", "cdn"):
        return dict(type="beisen", base=f"https://{h}")
    if "mokahr.com" in h and (m := re.search(r"/(campus-recruitment|campus_apply|social-recruitment|apply)/([^/?#]+)/(\d+)", u)):
        return dict(type="moka", host=h, path=m[1], org=m[2], site=int(m[3]))
    if h.endswith(".jobs.feishu.cn") and p and p[0] != "api":
        return dict(type="feishu", host=h, path=p[0])
    if h.endswith("hotjob.cn"):
        if m := re.search(r"/(SU[0-9a-f]{24})", u):
            return dict(type="hotjob", host=h, su=m[1])
        if m := re.search(r"/wt/([^/]+)/", u):
            return dict(type="hotjob_wt", base=f"https://{h}/wt/{m[1]}")
    return None


def look(url, browser):
    """打开一个网页，返回 (认出的系统, 值得继续看的链接, 可读句子, 是否用了浏览器)"""
    if browser:
        t, final, seen = S.render(url)
    else:
        r = S.http("GET", url)
        r.encoding = r.apparent_encoding if (r.encoding or "").lower() == "iso-8859-1" else r.encoding
        t, final, seen = r.text, r.url, []
    urls = [final] + seen + ATS.findall(t)
    links = []
    for m in re.finditer(r"<a\b[^>]*href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", t, re.S | re.I):
        u = urljoin(final, html.unescape(m[1]).strip())
        if not u.startswith("http"):
            continue
        urls.append(u)
        if LINK.search(u.split("//", 1)[1].partition("/")[2]) or LINK.search(S.text(m[2])):
            links.append(u)
    found = []
    for u in urls:
        c = parse(u)
        if c and c not in found:
            found.append(c)
    return found, list(dict.fromkeys(links)), S.readable(t), browser


def works(c):
    try:
        return len(S.ADAPTERS[c["type"]](c)) > 0
    except S.NoneNow:
        return c["type"] != "moka"  # 接口正常只是暂时没岗位，也算找到；Moka的空站分不清是不是废弃的，不算
    except Exception:
        return False


def find(name, starts):
    """先直接读，读不到再用浏览器。最多看两层、12个网页。"""
    base = {urlsplit(u).netloc.split(":")[0].split(".", 1)[-1] for u in starts}
    best, note = None, "网站打不开"
    for browser in (False, True):
        todo, done, tried = [(u, 0) for u in starts], set(), []
        while todo and len(done) < (12 if not browser else 5):
            u, depth = todo.pop(0)
            if u in done:
                continue
            done.add(u)
            try:
                found, links, lines, br = look(u, browser)
            except ImportError:
                break
            except Exception:
                continue
            note = "没找到招聘系统"
            for c in found:
                if c not in tried and len(tried) < 6:
                    tried.append(c)
                    if works(c):
                        return c, f"找到{c['type']}"
                    old = dict(c, type="beisen_html")  # 北森旧版官网没有接口，读网页
                    if c["type"] == "beisen" and works(old):
                        return old, "找到beisen_html"
            hits = [x for x in lines if re.search(r"intern|实习|暑期|校园招聘|校招|graduate (program|trainee|scheme)|management trainee", x, re.I)]
            if len(hits) >= 2 and (not best or len(hits) > best[0]):
                best = (len(hits), dict(type="page", url=u, strict=1, **({"render": 1} if br else {})))
            if depth < 2:
                links.sort(key=lambda x: not re.search(r"intern|campus|student|graduate|early|实习|校园", x, re.I))
                todo += [(x, depth + 1) for x in links[:8] if any(urlsplit(x).netloc.endswith(b) for b in base) and x not in done]
        if best and not browser:
            break
    return (best[1], "没有接口，改为盯网页") if best else (None, note)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--star", action="store_true")
    a.add_argument("--name", default="")
    a = a.parse_args()
    f = ROOT / "config/companies.json"
    cos, homes = json.loads(f.read_text("utf-8")), json.loads((ROOT / "config/homepages.json").read_text("utf-8"))
    st = ROOT / "data/state.json"
    bad = {k for k, v in (json.loads(st.read_text("utf-8"))["sources"] if st.exists() else {}).items() if v.get("fails", 0) >= 3}
    from .main import src_key
    need = [c for c in cos if c["name"] in homes and a.name in c["name"] and (c["star"] or not a.star) and (all(s.get("strict") for s in c["sources"]) or all(src_key(s) in bad for s in c["sources"]))]
    need.sort(key=lambda c: not c["star"])
    print(f"要找{len(need)}家")
    res = {}
    with cf.ThreadPoolExecutor(8) as ex:
        for c, (s, why) in zip(need, ex.map(lambda c: find(c["name"], homes[c["name"]]), need)):
            if s:
                c["sources"] = [s] + [x for x in c["sources"] if x["type"] != "page" and src_key(x) not in bad]
            res.setdefault(why if not why.startswith("找到") else "找到招聘系统", []).append(c["name"])
            print(f"{'★' if c['star'] else ' '} {c['name']}\t{why}\t{(s or {}).get('url') or json.dumps(s, ensure_ascii=False) if s else ''}", flush=True)
    f.write_text(json.dumps(cos, ensure_ascii=False, indent=0), "utf-8")
    print("\n" + "\n".join(f"{k}：{len(v)}家" for k, v in res.items()))
    left = [c["name"] for c in cos if not c["sources"]]
    print(f"现在能盯官网的一共{len(cos) - len(left)}家，还有{len(left)}家只能靠汇总清单或提醒")


if __name__ == "__main__":
    main()
