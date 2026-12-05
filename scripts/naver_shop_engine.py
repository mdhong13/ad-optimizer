# -*- coding: utf-8 -*-
"""naver_shop_engine.py — 네이버 쇼핑검색 광고 세팅 엔진(읽기 → 처방표 → 제외 키워드 넣기). pull, plan 은 광고 설정을 바꾸지 않는다.

    python -X utf8 scripts/naver_shop_engine.py pull --campaign "AP 벌크그룹" [--days 30]   # 네이버에서 읽어 data/naver_engine/<캠페인>/ 에 둔다
    python -X utf8 scripts/naver_shop_engine.py plan --campaign "AP 벌크그룹" [--target 500] # 받아 둔 자료로 처방표(plan.json)를 만든다 · 네트워크 없음

pull = 캠페인, 광고그룹, 상품(소재), 제외 키워드 + 날짜별 검색어 보고서(노출, 클릭, 비용 / 전환). 이미 받은 날은 건너뛴다.
plan = ① 제외 키워드 후보(클릭은 있는데 구매가 없거나 판 돈이 광고비보다 적은 검색어 · 비용 큰 순) ② 상품별 입찰가 후보(목표 광고비 대비 매출에 맞춘 값).
       세기만 한다. 넣을지는 노대표가 정한다.
apply = 제외 키워드 고치기(그룹 타겟 RESTRICT_KEYWORD_TARGET 을 PUT /ncc/targets/{id} 로 통째 갈아 끼운다). 기본은 미리보기, --fire 가 있어야 넣는다.
    python -X utf8 scripts/naver_shop_engine.py apply --campaign "AP 벌크그룹" --drop-brand --add "파워뱅크,전기히터" [--fire]
전환은 «구매»만 센다(네이버 /stats 의 ccnt, convAmt 는 장바구니 담기까지 합친 값이라 쓰지 않는다 · 11-24 실측).
열쇠 = D:/0_Dotcell/.env.global 의 NAVER_SEARCHAD_ACCESS_LICENSE / SECRET_KEY / CUSTOMER_ID. 값은 찍지 않는다.
"""
import argparse, base64, collections, datetime, glob, hashlib, hmac, io, json, os, re, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://api.searchad.naver.com"
REPORTS = ["SHOPPINGKEYWORD_DETAIL", "SHOPPINGKEYWORD_CONVERSION_DETAIL"]
BRAND = r"엠디홍|MD홍|퀀텀|QUANTUM|큐캣|QCAT"


def keys():
    e = {}
    for line in io.open("D:/0_Dotcell/.env.global", encoding="utf-8"):
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.rstrip("\r\n").split("=", 1); e[k.strip()] = v.strip()
    return e["NAVER_SEARCHAD_ACCESS_LICENSE"], e["NAVER_SEARCHAD_SECRET_KEY"], e["NAVER_SEARCHAD_CUSTOMER_ID"]


def call(uri, q=None, method="GET", body=None, raw_url=None):
    lic, sec, cid = keys()
    ts = str(int(time.time() * 1000))
    sig = base64.b64encode(hmac.new(sec.encode(), f"{ts}.{method}.{uri}".encode(), hashlib.sha256).digest()).decode()
    h = {"X-Timestamp": ts, "X-API-KEY": lic, "X-Customer": cid, "X-Signature": sig}
    data = None
    if body is not None:
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json; charset=UTF-8"
    url = raw_url or (BASE + uri + ("?" + urllib.parse.urlencode(q) if q else ""))
    try:
        raw = urllib.request.urlopen(urllib.request.Request(url, headers=h, data=data, method=method), timeout=120).read()
    except urllib.error.HTTPError as ex:
        return ex.code, ex.read().decode("utf-8", "replace")[:300]
    if raw_url:
        return 200, raw
    raw = raw.decode("utf-8", "replace")
    return 200, (json.loads(raw) if raw.strip() else None)


def home(campaign):
    d = os.path.join(ROOT, "data", "naver_engine", re.sub(r"[^\w가-힣]+", "_", campaign))
    os.makedirs(os.path.join(d, "reports"), exist_ok=True)
    return d


def pull(a):
    d = home(a.campaign)
    st, cs = call("/ncc/campaigns")
    if st != 200:
        sys.exit(f"⛔ 캠페인 읽기 실패 {st} {cs}")
    camp = [c for c in cs if c.get("name") == a.campaign]
    if not camp:
        sys.exit("⛔ 그런 캠페인 없음. 있는 것: " + ", ".join(c.get("name", "") for c in cs))
    camp = camp[0]
    st, gs = call("/ncc/adgroups", {"nccCampaignId": camp["nccCampaignId"]})
    groups = []
    for g in gs:
        gid = g["nccAdgroupId"]
        st, ads = call("/ncc/ads", {"nccAdgroupId": gid})
        # 쇼핑검색의 제외 키워드는 그룹의 타겟(RESTRICT_KEYWORD_TARGET)에 들어 있다. /restricted-keywords 는 다른 자리라 늘 0 이 나온다(11-24 실측).
        st2, tg = call("/ncc/targets", {"ownerId": gid})
        rk, mt = [], None
        for x in (tg if st2 == 200 and isinstance(tg, list) else []):
            if x.get("targetTp") == "RESTRICT_KEYWORD_TARGET" and isinstance(x.get("target"), list):
                rk = [{"keyword": k.get("keyword"), "type": k.get("type"), "targetId": x.get("nccTargetId")} for k in x["target"]]
            if x.get("targetTp") == "MEDIA_TARGET":
                mt = {"targetId": x.get("nccTargetId"), "target": x.get("target")}
        groups.append({"group": g, "ads": ads if st == 200 else [], "restricted": rk, "media_target": mt})
        print(f"  그룹 «{g.get('name')}» 상품 {len(groups[-1]['ads'])} · 제외 키워드 {len(groups[-1]['restricted'])} · 기본 입찰 {g.get('bidAmt')}")
    json.dump({"at": time.strftime("%Y-%m-%d %H:%M"), "camp": camp, "groups": groups}, open(d + "/campaign.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    today, jobs = datetime.date.today(), []
    for i in range(1, a.days + 1):
        day = (today - datetime.timedelta(days=i)).strftime("%Y%m%d")
        for tp in REPORTS:
            f = f"{d}/reports/{tp}_{day}.tsv"
            if os.path.exists(f):
                continue
            st, r = call("/stat-reports", method="POST", body={"reportTp": tp, "statDt": day})   # 내보내기 청하기(설정은 안 바뀐다)
            if st == 200:
                jobs.append((r["reportJobId"], f))
            else:
                print("  ⛔ 보고서 청하기 실패", tp, day, st, str(r)[:120])
            time.sleep(0.3)
    print(f"  청한 보고서 {len(jobs)}")
    for _ in range(60):
        if not jobs:
            break
        time.sleep(5)
        left = []
        for jid, f in jobs:
            st, r = call(f"/stat-reports/{jid}")
            s = r.get("status") if st == 200 else ""
            if s == "BUILT":
                st2, raw = call("/report-download", raw_url=r["downloadUrl"])
                if st2 == 200:
                    open(f, "wb").write(raw)
                else:
                    left.append((jid, f))
            elif s == "NONE":
                open(f, "wb").write(b"")
            elif s in ("ERROR", "AGGREGATING_ERROR"):
                print("  ⛔ 보고서 실패", os.path.basename(f), s)
            else:
                left.append((jid, f))
        jobs = left
    print(f"✅ 받음 → {d} · 못 받은 보고서 {len(jobs)}")


def plan(a):
    d = home(a.campaign)
    C = json.load(open(d + "/campaign.json", encoding="utf-8"))
    gids = {g["group"]["nccAdgroupId"] for g in C["groups"]}
    ads, have = {}, set()
    for g in C["groups"]:
        have |= {str(r.get("keyword", "")).replace(" ", "") for r in g["restricted"]}
        for ad in g["ads"]:
            ref, attr = ad.get("referenceData") or {}, ad.get("adAttr") or {}
            ads[ad["nccAdId"]] = {"name": ref.get("productTitle") or ref.get("productName") or ad["nccAdId"], "price": int(float(ref.get("lowPrice") or ref.get("mobilePrice") or 0)),
                                  "bid": g["group"].get("bidAmt") if attr.get("useGroupBidAmt") else attr.get("bidAmt"),
                                  "group_bid": bool(attr.get("useGroupBidAmt")), "on": not ad.get("userLock"), "group": g["group"].get("name")}
    days = set()
    kw, pair, prod =collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for f in sorted(glob.glob(d + "/reports/SHOPPINGKEYWORD_DETAIL_*.tsv")):
        for line in open(f, encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            if len(c) < 14 or c[3] not in gids:
                continue
            days.add(c[0])
            for t, key in ((kw, c[4]), (pair, (c[4], c[5])), (prod, c[5])):
                t[key]["imp"] += int(c[11]); t[key]["clk"] += int(c[12]); t[key]["cost"] += float(c[13])
    for f in sorted(glob.glob(d + "/reports/SHOPPINGKEYWORD_CONVERSION_DETAIL_*.tsv")):
        for line in open(f, encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            if len(c) < 15 or c[3] not in gids:
                continue
            buy = c[12] == "purchase"
            for t, key in ((kw, c[4]), (pair, (c[4], c[5])), (prod, c[5])):
                t[key]["buy" if buy else "cart"] += int(c[13])
                if buy:
                    t[key]["amt"] += float(c[14])
    if not days:
        sys.exit("⛔ 받아 둔 검색어 보고서가 없다 → pull 먼저")
    tot = collections.Counter()
    for v in kw.values():
        tot.update(v)
    brand = re.compile(a.brand, re.I)

    def top_ad(k):
        b = max(((ad, v["cost"]) for (kk, ad), v in pair.items() if kk == k), key=lambda t: t[1], default=(None, 0))[0]
        return ads.get(b, {}).get("name", "")

    exclude = []
    for k, v in sorted(kw.items(), key=lambda kv: -kv[1]["cost"]):
        if v["clk"] >= a.min_clicks and v["amt"] < v["cost"] and k.replace(" ", "") not in have:    # 구매가 없거나, 판 돈이 광고비보다 적은 말
            exclude.append({"do": False, "keyword": k, "match": "일치", "cost": round(v["cost"]), "clicks": v["clk"], "imp": v["imp"], "buy": v["buy"], "amt": round(v["amt"]), "cart": v["cart"],
                            "brand": bool(brand.search(k)), "product": top_ad(k)})
    bids = []
    for ad, v in sorted(prod.items(), key=lambda kv: -kv[1]["cost"]):
        if not v["clk"]:
            continue
        m = ads.get(ad, {"name": ad, "price": 0, "bid": None, "group_bid": True, "on": True})
        cpc = v["cost"] / v["clk"]; ror = 100 * v["amt"] / v["cost"] if v["cost"] else 0
        row = {"do": False, "ad": ad, "product": m["name"], "price": m["price"], "on": m["on"], "bid_now": m["bid"], "group_bid": m["group_bid"],
               "cost": round(v["cost"]), "clicks": v["clk"], "cpc": round(cpc), "buy": v["buy"], "amt": round(v["amt"]), "cart": v["cart"], "ror_pct": round(ror),
               "cost_per_buy": round(v["cost"] / v["buy"]) if v["buy"] else None, "bid_new": None, "why": ""}
        if v["clk"] < a.min_bid_clicks:
            row["why"] = f"클릭 {v['clk']}회라 표본이 모자람"
        elif ror >= a.target:
            row["why"] = "목표 이상 · 그대로"
        else:
            new = max(a.floor, int(round(cpc * (ror / a.target if ror else a.zero_cut), -1)))
            row["bid_new"] = min(new, m["bid"] or new)
            row["why"] = f"광고비 대비 매출 {round(ror)}% < 목표 {a.target}%" + ("" if ror else f" · 구매 0건이라 지금 클릭값의 {int(a.zero_cut * 100)}%")
        bids.append(row)
    out = {"made": time.strftime("%Y-%m-%d %H:%M"), "campaign": a.campaign, "days": sorted(days), "target_ror_pct": a.target,
           "total": {"cost": round(tot["cost"]), "clicks": tot["clk"], "imp": tot["imp"], "buy": tot["buy"], "amt": round(tot["amt"]), "cart": tot["cart"], "keywords": len(kw)},
           "restricted_now": sorted(have), "exclude": exclude, "bids": bids}
    json.dump(out, open(d + "/plan.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    t = out["total"]
    print(f"«{a.campaign}» {min(days)}~{max(days)} 광고가 돈 날 {len(days)}일 · 광고비 {t['cost']:,} · 클릭 {t['clicks']:,} · 구매 {t['buy']}건 {t['amt']:,}원"
          f" (광고비 대비 {round(100 * t['amt'] / max(t['cost'], 1))}%) · 장바구니 {t['cart']} · 검색어 {t['keywords']:,}개 · 지금 제외 키워드 {len(have)}개")
    print(f"── 제외 키워드 후보 {len(exclude)}개(클릭 {a.min_clicks}회 이상, 구매 매출 < 광고비) · 비용 합 {sum(r['cost'] for r in exclude):,}")
    for r in exclude[:a.show]:
        print(f"   {r['keyword'][:20]:<20} 비용 {r['cost']:>8,} 클릭 {r['clicks']:>4} 구매 {r['buy']}건 {r['amt']:>7,} 장바구니 {r['cart']:>2} {'상호' if r['brand'] else '  '} → {r['product'].replace('MD홍 ', '')[:26]}")
    print(f"── 상품별 입찰가 후보(목표 {a.target}%)")
    for r in bids:
        new = f"{r['bid_new']:>5}" if r["bid_new"] else "  그대로"
        print(f"   {r['product'].replace('MD홍 ', '')[:28]:<28} 가격 {r['price']:>9,} 비용 {r['cost']:>8,} 클릭당 {r['cpc']:>5} 구매 {r['buy']:>2}건 {r['ror_pct']:>5}% | 입찰 {r['bid_now']} → {new} · {r['why']}")
    print(f"📋 {d}/plan.json")


def norm(k):
    return str(k or "").replace(" ", "").upper()


def apply(a):
    """제외 키워드 고치기. 기본은 미리보기(네이버에 아무것도 안 보냄). --fire 를 붙여야 넣는다(노대표 승인 뒤).
    넣을 말 = --add 쉼표 목록 + plan.json 의 exclude 가운데 "do": true 인 줄. 뺄 말 = --drop 쉼표 목록 + (--drop-brand 면) 상호 낱말."""
    d = home(a.campaign)
    st, cs = call("/ncc/campaigns")
    camp = [c for c in (cs if st == 200 else []) if c.get("name") == a.campaign]
    if not camp:
        sys.exit(f"⛔ 캠페인을 못 찾음 {st}")
    st, gs = call("/ncc/adgroups", {"nccCampaignId": camp[0]["nccCampaignId"]})
    gs = [g for g in gs if not a.group or g.get("name") == a.group]
    if len(gs) != 1:
        sys.exit("⛔ 광고그룹이 하나로 안 좁혀짐 → --group <이름>. 있는 것: " + ", ".join(g.get("name", "") for g in gs))
    gid = gs[0]["nccAdgroupId"]
    st, tg = call("/ncc/targets", {"ownerId": gid})
    tgt = [x for x in (tg if st == 200 else []) if x.get("targetTp") == "RESTRICT_KEYWORD_TARGET"]
    if not tgt:
        sys.exit(f"⛔ 제외 키워드 타겟이 없음 {st}")
    tgt = tgt[0]
    now = tgt.get("target") if isinstance(tgt.get("target"), list) else []
    add = [k.strip() for k in (a.add or "").split(",") if k.strip()]
    if os.path.exists(d + "/plan.json"):
        add += [r["keyword"] for r in json.load(open(d + "/plan.json", encoding="utf-8")).get("exclude", []) if r.get("do")]
    drop = {norm(k) for k in (a.drop or "").split(",") if k.strip()}
    brand = re.compile(a.brand, re.I)
    out, gone = [], []
    for k in now:
        if norm(k.get("keyword")) in drop or (a.drop_brand and brand.search(str(k.get("keyword")))):
            gone.append(k.get("keyword"))
        else:
            out.append(k)
    have, new = {norm(k.get("keyword")) for k in out}, []
    for k in add:
        if norm(k) not in have:
            have.add(norm(k)); new.append(k); out.append({"keyword": k.replace(" ", ""), "type": 1, "date": int(time.time())})   # type 1 = 일치(1월에 넣은 49개와 같은 꼴)
    print(f"«{a.campaign}» / «{gs[0].get('name')}» 제외 키워드 지금 {len(now)}개 → 고친 뒤 {len(out)}개")
    print(f"── 빼는 말 {len(gone)}개(이 검색에 다시 광고가 뜬다): " + ", ".join(gone))
    print(f"── 넣는 말 {len(new)}개(일치 · 이 말 그대로 검색할 때만 광고가 안 뜬다): " + ", ".join(new))
    if not gone and not new:
        print("바꿀 것이 없다"); return
    if not a.fire:
        print("미리보기만 했다. 네이버에는 아무것도 보내지 않았다. 넣으려면 같은 명령에 --fire"); return
    open(d + "/apply_log.jsonl", "a", encoding="utf-8").write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "target": tgt["nccTargetId"], "before": now, "dropped": gone, "added": new,
                                                                         "why": getattr(a, "why", None) or ""}, ensure_ascii=False) + "\n")
    uri = "/ncc/targets/" + tgt["nccTargetId"]
    st, r = call(uri, method="PUT", body={"nccTargetId": tgt["nccTargetId"], "ownerId": gid, "targetTp": "RESTRICT_KEYWORD_TARGET", "target": out})
    if st != 200:
        sys.exit(f"⛔ 넣기 실패 {st} {str(r)[:300]} · 광고 설정은 그대로다")
    time.sleep(2)
    st, tg = call("/ncc/targets", {"ownerId": gid})
    back = [x for x in tg if x.get("targetTp") == "RESTRICT_KEYWORD_TARGET"][0].get("target") or []
    got = {norm(k.get("keyword")) for k in back}
    miss = [k for k in new if norm(k) not in got]; still = [k for k in gone if norm(k) in got]
    print(("✅" if not miss and not still and len(back) == len(out) else "⛔") + f" 되읽기 {len(back)}개 · 안 들어간 말 {miss} · 안 빠진 말 {still} · 되돌릴 자료 = {d}/apply_log.jsonl")
    if a.cmd == "apply":
        journal(a)


def rows(d, gids):
    det, conv = [], []
    for f in sorted(glob.glob(d + "/reports/SHOPPINGKEYWORD_DETAIL_*.tsv")):
        for line in open(f, encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            if len(c) >= 14 and c[3] in gids:
                det.append({"day": c[0], "kw": c[4], "ad": c[5], "media": c[9], "dev": c[10], "imp": int(c[11]), "clk": int(c[12]), "cost": float(c[13]),
                            "rank": float(c[14]) if len(c) > 14 and c[14].replace(".", "").isdigit() else 0})
    for f in sorted(glob.glob(d + "/reports/SHOPPINGKEYWORD_CONVERSION_DETAIL_*.tsv")):
        for line in open(f, encoding="utf-8"):
            c = line.rstrip("\n").split("\t")
            if len(c) >= 15 and c[3] in gids:
                conv.append({"day": c[0], "kw": c[4], "ad": c[5], "media": c[9], "dev": c[10], "buy": c[12] == "purchase", "n": int(c[13]), "amt": float(c[14])})
    return det, conv


def fold(det, conv, key, keep=lambda r: True):
    t = collections.defaultdict(collections.Counter)
    for r in det:
        if keep(r):
            x = t[key(r)]; x["imp"] += r["imp"]; x["clk"] += r["clk"]; x["cost"] += r["cost"]; x["rank"] += r["rank"]
    for r in conv:
        if keep(r):
            x = t[key(r)]
            if r["buy"]:
                x["buy"] += r["n"]; x["amt"] += r["amt"]
            else:
                x["cart"] += r["n"]
    return t


def ror(v):
    return round(100 * v["amt"] / v["cost"]) if v["cost"] else 0


def line(v):
    return f"비용 {round(v['cost']):>9,} · 클릭 {v['clk']:>5,} · 구매 {v['buy']:>2}건 {round(v['amt']):>10,} = {ror(v):>5}%"


def ymd(s):
    return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))


def jdir(campaign):
    """일지와 성적표 자리(git 안 · 사람이 읽는 기록). 받아 둔 보고서와 기계용 기록은 data/naver_engine/ (git 밖)."""
    p = os.path.join(ROOT, "docs", "naver_ads", re.sub(r"[^\w가-힣]+", "_", campaign))
    os.makedirs(p, exist_ok=True)
    return p


def score(campaign, brand_re, growth=1.01):
    """날짜별 성적표를 받아 둔 보고서로 통째 다시 쓴다(성적.csv). 기준(baseline.json)은 처음 한 번만 적는다.
    전체 = 광고 보고서 그대로. 일반 = 상호 낱말이 든 검색을 뺀 것(상호 검색은 광고 없이도 팔린다 · 노대표 11-24).
    하루하루는 구매 한두 건에 출렁이므로 «지난 14일 합»으로 본다. 목표선 = 기준 × 1.01^(지난 날 수)."""
    d, jd = home(campaign), jdir(campaign)
    C = json.load(open(d + "/campaign.json", encoding="utf-8"))
    det, conv = rows(d, {g["group"]["nccAdgroupId"] for g in C["groups"]})
    br = re.compile(brand_re, re.I)
    A, Gn = fold(det, conv, lambda r: r["day"]), fold(det, conv, lambda r: r["day"], lambda r: not br.search(r["kw"]))
    days = sorted(set(A))
    if not days:
        return None
    out, day = [], ymd(days[0])
    end = max(ymd(days[-1]), datetime.date.today() - datetime.timedelta(days=1))
    while day <= end:
        k = day.strftime("%Y%m%d")
        w = [(day - datetime.timedelta(days=i)).strftime("%Y%m%d") for i in range(14)]
        s14, g14 = collections.Counter(), collections.Counter()
        for x in w:
            s14.update(A.get(x, {})); g14.update(Gn.get(x, {}))
        a_, g_ = A.get(k, collections.Counter()), Gn.get(k, collections.Counter())
        out.append({"day": k, "cost": round(a_["cost"]), "clk": a_["clk"], "buy": a_["buy"], "amt": round(a_["amt"]), "ror": ror(a_), "gen_cost": round(g_["cost"]), "gen_buy": g_["buy"], "gen_amt": round(g_["amt"]),
                    "gen_ror": ror(g_), "cost14": round(s14["cost"]), "buy14": s14["buy"], "amt14": round(s14["amt"]), "ror14": ror(s14), "gen_cost14": round(g14["cost"]), "gen_amt14": round(g14["amt"]), "gen_ror14": ror(g14)})
        day += datetime.timedelta(days=1)
    bf = jd + "/baseline.json"
    if not os.path.exists(bf):
        last = [r for r in out if r["day"] < time.strftime("%Y%m%d")][-1]
        tot, gtot = collections.Counter(), collections.Counter()
        for v in A.values():
            tot.update(v)
        for v in Gn.values():
            gtot.update(v)
        json.dump({"made": time.strftime("%Y-%m-%d"), "through": last["day"], "ror14": last["ror14"], "gen_ror14": last["gen_ror14"], "cost14": last["cost14"], "amt14": last["amt14"],
                   "gen_cost14": last["gen_cost14"], "gen_amt14": last["gen_amt14"], "window": f"{days[0]}~{days[-1]}", "window_ror": ror(tot), "window_gen_ror": ror(gtot),
                   "note": "손대기 전 성적. ror = 광고비 대비 구매 매출(%). gen = 상호 검색을 뺀 일반 검색. 14 = 그날까지 14일 합."}, open(bf, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    base = json.load(open(bf, encoding="utf-8"))
    for r in out:
        n = (ymd(r["day"]) - ymd(base["through"])).days
        r["goal14"] = round(base["ror14"] * growth ** n) if n >= 0 else ""
        r["gen_goal14"] = round(base["gen_ror14"] * growth ** n) if n >= 0 else ""
    cols = list(out[0].keys())
    open(jd + "/성적.csv", "w", encoding="utf-8-sig").write(",".join(cols) + "\n" + "".join(",".join(str(r[c]) for c in cols) + "\n" for r in out))
    return base, out


def journal(a, day=None):
    """그날 일지 한 절을 기록(apply_log, nightly_log)과 성적표로 다시 쓴다. 몇 번 불러도 같은 절이 나온다."""
    d, jd = home(a.campaign), jdir(a.campaign)
    day = day or time.strftime("%Y%m%d")
    iso = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    sc = score(a.campaign, a.brand)
    L = [f"## {iso}"]
    if sc:
        base, out = sc
        r = [x for x in out if x["day"] < day][-1]
        L.append(f"- 성적({r['day'][4:6]}-{r['day'][6:]}까지 14일): 광고비 {r['cost14']:,} → 구매 {r['buy14']}건 {r['amt14']:,}원 = **{r['ror14']}%** · 상호 검색을 뺀 일반 = **{r['gen_ror14']}%**")
        L.append(f"- 목표선(기준 {base['ror14']}% / 일반 {base['gen_ror14']}%에서 하루 1%씩): 전체 {r['goal14']}% → 지금 {r['ror14']}%({r['ror14'] - r['goal14']:+}) · 일반 {r['gen_goal14']}% → 지금 {r['gen_ror14']}%({r['gen_ror14'] - r['gen_goal14']:+})")
    ch = []
    for h in (json.loads(x) for x in open(d + "/apply_log.jsonl", encoding="utf-8") if x.strip()) if os.path.exists(d + "/apply_log.jsonl") else []:
        if h["at"][:10] == iso:
            if h.get("added"):
                ch.append(f"{h['at'][11:16]} 제외 키워드 {len(h['added'])}개 넣음(일치): {', '.join(h['added'])}" + (f" · 까닭: {h['why']}" if h.get("why") else ""))
            if h.get("dropped"):
                ch.append(f"{h['at'][11:16]} 제외 키워드 {len(h['dropped'])}개 뺌: {', '.join(h['dropped'])}" + (f" · 까닭: {h['why']}" if h.get("why") else ""))
    checks = []
    for h in (json.loads(x) for x in open(d + "/nightly_log.jsonl", encoding="utf-8") if x.strip()) if os.path.exists(d + "/nightly_log.jsonl") else []:
        if h.get("day") != day:
            continue
        if h["kind"] == "bid":
            ch.append(f"입찰가 {h['name'][:26]} {h['before']} → {h['after']} · 까닭: {h.get('why', '')} · 그때 성적: {' '.join(h['basis'].split())}")
        elif h["kind"] == "pc":
            ch.append(f"PC 비중 {h['before']}% → {h['after']}% · 까닭: {h.get('why', '')} · 그때 PC 성적: {' '.join(h['basis'].split())}")
        elif h["kind"] == "media":
            ch.append(f"매체 뺌: {h['name']} · 까닭: {h.get('why', '')} · 그때 성적: {' '.join(h['basis'].split())}")
        elif h["kind"] == "budget":
            ch.append(f"{h.get('at', '')} 캠페인 하루 예산 {h['before']:,} → {h['after']:,} · 까닭: {h.get('why', '')}")
        elif h["kind"] == "run":
            checks = h.get("checks") or checks
    L.append(f"- 바꾼 것 {len(ch)}가지" if ch else "- 바꾼 것 없음(기준에 걸린 것이 없다)")
    L += ["  - " + c for c in ch]
    if checks:
        L.append("- 지난 변경의 앞뒤")
        L += ["  - " + " ".join(c.lstrip("- ").split()) for c in checks]
    jf = jd + "/일지.md"
    head = f"# 네이버 광고 일지 — {a.campaign}\n\n광고 설정을 바꾼 날마다, 그리고 밤 점검이 돈 날마다 한 절씩 쌓인다(새 날이 위). 숫자 = 광고비 대비 구매 매출. 날짜별 표 = 성적.csv, 기준 = baseline.json.\n"
    old = open(jf, encoding="utf-8").read() if os.path.exists(jf) else head
    parts = old.split("\n## ")
    secs = [s for s in parts[1:] if not s.startswith(iso)]
    open(jf, "w", encoding="utf-8").write(parts[0].rstrip("\n") + "\n\n" + "\n".join(L) + "\n" + "".join("\n## " + s.rstrip("\n") + "\n" for s in secs))
    print("📓", jf)


def nightly(a):
    """매일 밤 한 바퀴: ① 어제까지 받기 ② 결과 확인(날짜별, 지난 변경의 앞뒤) ③ 오늘 고칠 것(제외 키워드, 상품 입찰가, PC 비중) ④ --fire 면 넣고 되읽기 ⑤ 보고서.
    규칙의 숫자는 전부 인자다(--target-low 등). 한 번 고친 상품과 PC 비중은 --cooldown 일 동안 다시 안 건드리고, 그 뒤 자료로만 다시 판단한다."""
    d = home(a.campaign)
    today = time.strftime("%Y%m%d")
    logf = d + "/nightly_log.jsonl"
    hist = [json.loads(x) for x in open(logf, encoding="utf-8") if x.strip()] if os.path.exists(logf) else []
    if a.fire and not a.force and any(h.get("kind") == "run" and h.get("day") == today for h in hist):
        print("오늘은 이미 돌았다(다시 돌리려면 --force)"); return
    if not a.no_pull:
        pull(a)
    C = json.load(open(d + "/campaign.json", encoding="utf-8"))
    gs = [x for x in C["groups"] if not a.group or x["group"].get("name") == a.group]
    if len(gs) != 1:
        sys.exit("⛔ 광고그룹이 하나로 안 좁혀짐 → --group <이름>")
    G = gs[0]; g = G["group"]; gid = g["nccAdgroupId"]
    have = {norm(r.get("keyword")) for r in G["restricted"]}
    brand = re.compile(a.brand, re.I)
    det, conv = rows(d, {gid})
    days = sorted({r["day"] for r in det})
    if not days:
        sys.exit("⛔ 받아 둔 보고서가 없다")
    live = lambda r: norm(r["kw"]) not in have and not brand.search(r["kw"])     # 앞으로도 광고가 뜰 일반 검색(제외한 말과 상호 검색은 뺀다)
    ads = {}
    for ad in G["ads"]:
        ref, attr = ad.get("referenceData") or {}, ad.get("adAttr") or {}
        ads[ad["nccAdId"]] = {"name": (ref.get("productTitle") or ad["nccAdId"]).replace("MD홍 ", ""), "price": int(float(ref.get("lowPrice") or 0)), "raw": ad,
                              "bid": g.get("bidAmt") if attr.get("useGroupBidAmt") else attr.get("bidAmt"), "on": not ad.get("userLock")}
    L = []

    def say(s=""):
        L.append(s); print(s)

    last = {}
    for h in hist:
        if h.get("key"):
            last[h["key"]] = max(last.get(h["key"], ""), h["day"])

    def cool(key):
        return bool(last.get(key)) and (ymd(today) - ymd(last[key])).days < a.cooldown

    say(f"# 네이버 쇼핑검색 «{a.campaign}» 밤 점검 {time.strftime('%Y-%m-%d %H:%M')}{'' if a.fire else ' (미리보기 · 아무것도 안 바꿈)'}")
    say(f"자료 {min(days)}~{max(days)} · 광고가 돈 날 {len(days)}일 · 제외 키워드 {len(have)}개 · 그룹 입찰 {g.get('bidAmt')} · PC 비중 {g.get('pcNetworkBidWeight')}% · 하루 예산 {C['camp'].get('dailyBudget'):,}")
    # ── ② 결과 확인
    say(); say("## 결과 확인 — 지난 14일(일반 = 제외한 말과 상호 검색을 뺀 것)")
    byday, byday_live = fold(det, conv, lambda r: r["day"]), fold(det, conv, lambda r: r["day"], live)
    for i in range(14, 0, -1):
        dd = (ymd(today) - datetime.timedelta(days=i)).strftime("%Y%m%d")
        say(f"- {dd[4:6]}-{dd[6:]} 전체 {line(byday[dd])} | 일반 {line(byday_live[dd])}" if dd in byday else f"- {dd[4:6]}-{dd[6:]} 광고가 안 돌았다(비용 0)")
    alog = [json.loads(x) for x in open(d + "/apply_log.jsonl", encoding="utf-8") if x.strip()] if os.path.exists(d + "/apply_log.jsonl") else []
    if alog or hist:
        say(); say("## 지난 변경의 앞뒤")
    n0 = len(L)
    for h in hist:
        if h.get("kind") == "media":
            af = fold(det, conv, lambda r: 0, lambda r: r["media"] == h["media"] and r["day"] > h["day"])[0]
            say(f"- {h['day'][4:6]}-{h['day'][6:]} 매체 {h['name']} 뺌 · 뺀 뒤 그 매체에 나간 돈 {round(af['cost']):,}원(0이어야 정상)")
    for h in alog:
        if not h.get("added"):
            continue
        day = h["at"][:10].replace("-", ""); ws = {norm(k) for k in h["added"]}
        bf = fold(det, conv, lambda r: 0, lambda r: norm(r["kw"]) in ws and r["day"] < day)[0]
        af = fold(det, conv, lambda r: 0, lambda r: norm(r["kw"]) in ws and r["day"] > day)[0]
        n_af = len({r["day"] for r in det if r["day"] > day})
        say(f"- {day[4:6]}-{day[6:]} 제외 키워드 {len(ws)}개 넣음 · 넣기 전 {line(bf)} · 넣은 뒤 {n_af}일 동안 그 말에 나간 돈 {round(af['cost']):,}원(0이어야 정상)")
    for h in hist:
        if h.get("kind") == "bid":
            af = fold(det, conv, lambda r: 0, lambda r: live(r) and r["ad"] == h["ad"] and r["day"] > h["day"])[0]
            say(f"- {h['day'][4:6]}-{h['day'][6:]} {h['name'][:24]} 입찰 {h['before']} → {h['after']} · 앞 {h['basis']} · 뒤 {line(af)}")
        if h.get("kind") == "pc":
            af = fold(det, conv, lambda r: 0, lambda r: live(r) and r["dev"] == "P" and r["day"] > h["day"])[0]
            say(f"- {h['day'][4:6]}-{h['day'][6:]} PC 비중 {h['before']}% → {h['after']}% · 앞 {h['basis']} · 뒤 {line(af)}")
    checks = L[n0:]
    # ── ③-가 제외 키워드
    say(); say(f"## 오늘 고칠 것 ① 제외 키워드(일치) — 그 말에 쓴 광고비가 상품값의 {int(a.price_ratio * 100)}%를 넘었는데 판 돈이 광고비보다 적은 말")
    kw = fold(det, conv, lambda r: r["kw"], live)
    pair = fold(det, conv, lambda r: (r["kw"], r["ad"]), live)
    top = {}
    for (k, ad), v in pair.items():
        if v["cost"] > top.get(k, (None, -1))[1]:
            top[k] = (ad, v["cost"])
    new_ex, near = [], []
    for k, v in sorted(kw.items(), key=lambda kv: -kv[1]["cost"]):
        m = ads.get(top.get(k, (None, 0))[0], {"name": "?", "price": 0})
        if v["clk"] < a.min_clicks or v["amt"] >= v["cost"] or not m["price"]:
            continue
        (new_ex if v["cost"] >= m["price"] * a.price_ratio else near).append((k, v, m))
    for k, v, m in new_ex[:a.max_new]:
        say(f"- 넣음: {k} · {line(v)} · 장바구니 {v['cart']} · 주로 뜬 상품 {m['name'][:22]}({m['price']:,}원)")
    if not new_ex:
        say("- 오늘은 없음")
    say(f"- 지켜보는 말(아직 기준 아래 · 구매 0건) 위 8개: " + ", ".join(f"{k} {round(v['cost']):,}/{int(m['price'] * a.price_ratio):,}" for k, v, m in near[:8]))
    # ── ③-나 상품 입찰가
    say(); say(f"## 오늘 고칠 것 ② 상품 입찰가 — 일반 검색 기준 · 목표 {a.target_low}% 아래면 내리고, {a.target_high}% 위(구매 3건 이상, 평균 순위 3위 밖)면 15% 올림 · 한 번 고치면 {a.cooldown}일 지켜봄")
    bids = []
    for ad, m in sorted(ads.items(), key=lambda kv: -fold(det, conv, lambda r: 0, lambda r, ad=kv[0]: live(r) and r["ad"] == ad)[0]["cost"]):
        if not m["on"]:
            continue
        key = "bid:" + ad; since = last.get(key, "")
        v = fold(det, conv, lambda r: 0, lambda r: live(r) and r["ad"] == ad and r["day"] > since)[0]
        if not v["clk"]:
            continue
        rk = v["rank"] / max(v["imp"], 1); new, why = None, ""
        if cool(key):
            why = f"{last[key][4:6]}-{last[key][6:]}에 고침 · {a.cooldown}일 지켜보는 중"
        elif v["clk"] < a.min_bid_clicks:
            why = f"클릭 {v['clk']}회 · 표본 모자람({a.min_bid_clicks}회부터 판단)"
        elif not v["buy"]:
            if v["cost"] >= m["price"] * a.price_ratio:
                new, why = m["bid"] * 0.85, f"구매 0건인데 광고비가 상품값의 {int(a.price_ratio * 100)}%를 넘음 → 15% 내림"
            else:
                why = f"구매 0건 · 광고비가 아직 상품값의 {round(100 * v['cost'] / max(m['price'], 1))}%"
        elif ror(v) < a.target_low:
            new, why = max(m["bid"] * 0.5, m["bid"] * ror(v) / a.target_low), f"{ror(v)}% < 목표 {a.target_low}% → 그 비율만큼 내림(한 번에 절반까지)"
        elif ror(v) >= a.target_high and v["buy"] >= 3 and rk > 3 and m["bid"] < a.ceil:
            new, why = min(a.ceil, m["bid"] * 1.15), f"{ror(v)}% ≥ {a.target_high}% · 평균 {rk:.1f}위 → 15% 올림"
        else:
            why = "그대로"
        if new is not None:
            new = max(a.floor, int(round(new, -1)))
            if new == m["bid"]:
                new, why = None, why + " · 이미 바닥"
        say(f"- {m['name'][:26]:<26} {m['price']:>9,}원 · {line(v)} · 평균 {rk:.1f}위 · 입찰 {m['bid']}" + (f" → **{new}**" if new else "") + f" · {why}")
        if new:
            bids.append((ad, m, new, line(v), why))
    # ── ③-다 PC 비중
    say(); say("## 오늘 고칠 것 ③ PC 비중")
    since = last.get("pc", "")
    dev = fold(det, conv, lambda r: r["dev"], lambda r: live(r) and r["day"] > since)
    P, M = dev["P"], dev["M"]; pcw, pc_new = g.get("pcNetworkBidWeight") or 100, None
    say(f"- PC {line(P)} | 모바일 {line(M)}")
    if cool("pc"):
        say(f"- {last['pc'][4:6]}-{last['pc'][6:]}에 고침 · {a.cooldown}일 지켜보는 중")
    elif P["clk"] >= 200 and ror(M) and ror(P) < a.target_low and ror(P) < ror(M) * 0.6:
        pc_new = max(a.pc_floor, int(round(max(pcw * 0.5, pcw * ror(P) / ror(M)), -1)))
        pc_new = None if pc_new >= pcw else pc_new
        say(f"- PC 가 모바일의 {round(100 * ror(P) / ror(M))}% 성적 → 비중 {pcw}% → **{pc_new or pcw}%**")
    else:
        say("- 그대로")
    # ── ③-라 매체
    say(); say(f"## 오늘 고칠 것 ④ 매체 — 네이버 밖 매체(다음, 빙, 네이트, 줌 등) 가운데 클릭 {a.media_clicks}회 이상인데 구매 0건인 곳을 뺀다")
    nf = os.path.join(ROOT, "data", "naver_engine", "media_names.json")
    mname = {k: v.get("name", "") for k, v in json.load(open(nf, encoding="utf-8")).items()} if os.path.exists(nf) else {}
    MT = G.get("media_target") or {}
    black = {str(x) for x in (((MT.get("target") or {}).get("black") or {}).get("media") or [])}
    med = fold(det, conv, lambda r: r["media"], live)
    cut_media = []
    for k, v in sorted(med.items(), key=lambda kv: -kv[1]["cost"]):
        nm = mname.get(k, "")
        if not v["cost"]:
            continue
        out_naver = bool(nm) and not nm.startswith("네이버")
        hit = out_naver and k not in black and v["clk"] >= a.media_clicks and not v["buy"] and bool(MT.get("targetId"))
        say(f"- {(nm or '이름 모름 ' + k)[:26]:<26} {line(v)} · 장바구니 {v['cart']}" + (" → **뺌**" if hit else " · 이미 뺌" if k in black else ""))
        if hit:
            cut_media.append((k, nm, line(v)))
    # ── 보기만
    say(); say("## 보기만(도구가 안 고치는 것)")
    say("- 시간대, 요일, 지역: 받아 둔 보고서에서 구매는 «산 시각»으로 잡히고 지역 칸이 없어 아직 판단하지 않는다")
    say(f"- 그룹 설정: 확장 검색 {'켜짐' if g.get('useExpSearch') else '꺼짐'} · AI 광고 {'켜짐' if g.get('aiAdsOptIn') else '꺼짐'} · 캠페인 노출 방식 {C['camp'].get('deliveryMethod')}")
    yd = (ymd(today) - datetime.timedelta(days=1)).strftime("%Y%m%d")
    if yd not in byday:
        say("- ⚠ 어제 광고비가 0이다(비즈머니, 예산, 꺼짐 가운데 하나 · 도구는 까닭을 모른다)")
    # ── ④ 넣기
    if a.fire:
        say(); say("## 넣은 결과")
        if new_ex:
            a.add, a.drop, a.drop_brand = ",".join(k for k, _, _ in new_ex[:a.max_new]), None, False
            apply(a)
            L.append("- 제외 키워드 " + a.add)
        for k, nm, basis in cut_media:
            tg = json.loads(json.dumps(MT["target"]))
            tg.setdefault("black", {}); tg["black"]["media"] = list(tg["black"].get("media") or []) + [int(k)]
            st, r = call("/ncc/targets/" + MT["targetId"], method="PUT", body={"nccTargetId": MT["targetId"], "ownerId": gid, "targetTp": "MEDIA_TARGET", "target": tg})
            st2, back = call("/ncc/targets", {"ownerId": gid})
            now_b = [str(x) for t in (back if st2 == 200 and isinstance(back, list) else []) if t.get("targetTp") == "MEDIA_TARGET" for x in (((t.get("target") or {}).get("black") or {}).get("media") or [])]
            ok = st == 200 and k in now_b
            say(f"- {'✅' if ok else '⛔'} 매체 {nm} 뺌" + ("" if ok else f" · 응답 {st} {str(r)[:160]} · 되읽기 {now_b}"))
            if ok:
                MT["target"] = tg
                hist.append({"kind": "media", "key": "media:" + k, "media": k, "name": nm, "day": today, "basis": basis, "why": f"네이버 밖 매체 · 클릭 {a.media_clicks}회 넘도록 구매 0건"})
        for ad, m, new, basis, why in bids:
            raw = m["raw"]
            st, r = call("/ncc/ads/" + ad, {"fields": "adAttr"}, "PUT", {"nccAdId": ad, "type": raw.get("type"), "adAttr": dict(raw.get("adAttr") or {}, bidAmt=new, useGroupBidAmt=False)})
            st2, b = call("/ncc/ads/" + ad)
            got = ((b or {}).get("adAttr") or {}) if st2 == 200 and isinstance(b, dict) else {}
            ok = st == 200 and got.get("bidAmt") == new and not got.get("useGroupBidAmt")
            say(f"- {'✅' if ok else '⛔'} {m['name'][:26]} 입찰 {m['bid']} → {new}" + ("" if ok else f" · 응답 {st} {str(r)[:160]} · 되읽기 {got}"))
            if ok:
                hist.append({"kind": "bid", "key": "bid:" + ad, "ad": ad, "name": m["name"], "day": today, "before": m["bid"], "after": new, "basis": basis, "why": why})
        if pc_new:
            st, r = call("/ncc/adgroups/" + gid, {"fields": "networkBidWeight"}, "PUT", {"nccAdgroupId": gid, "pcNetworkBidWeight": pc_new, "mobileNetworkBidWeight": g.get("mobileNetworkBidWeight") or 100})
            st2, b = call("/ncc/adgroups/" + gid)
            ok = st == 200 and st2 == 200 and (b or {}).get("pcNetworkBidWeight") == pc_new
            say(f"- {'✅' if ok else '⛔'} PC 비중 {pcw}% → {pc_new}%" + ("" if ok else f" · 응답 {st} {str(r)[:160]}"))
            if ok:
                hist.append({"kind": "pc", "key": "pc", "day": today, "before": pcw, "after": pc_new, "basis": line(P), "why": f"PC 가 모바일의 {round(100 * ror(P) / max(ror(M), 1))}% 성적"})
        hist = [h for h in hist if not (h.get("kind") == "run" and h.get("day") == today)]
        hist.append({"kind": "run", "day": today, "at": time.strftime("%H:%M"), "excluded": [k for k, _, _ in new_ex[:a.max_new]], "bids": len(bids), "pc": pc_new, "media": [k for k, _, _ in cut_media], "checks": checks})
        open(logf, "w", encoding="utf-8").write("".join(json.dumps(h, ensure_ascii=False) + "\n" for h in hist))
    os.makedirs(d + "/nightly", exist_ok=True)
    rp = f"{d}/nightly/{today[:4]}-{today[4:6]}-{today[6:]}{'' if a.fire else '_미리보기'}.md"
    open(rp, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("📋", rp)
    if a.fire:
        journal(a)
        try:
            brief(a)            # 헤르메스 아침 보고 글(실패해도 밤 점검은 끝난 것 · 미니PC 쪽이 «글이 안 왔다»고 알린다)
        except Exception as ex:  # noqa: BLE001
            print("⚠ 아침 보고 글 못 씀:", type(ex).__name__, str(ex)[:200])
        jd = jdir(a.campaign)       # 일지와 성적표는 그 자리에서 커밋(이 폴더만 · 올리지는 않는다)
        subprocess.run(["git", "-C", ROOT, "add", "--", jd], capture_output=True)
        r = subprocess.run(["git", "-C", ROOT, "commit", "-q", "-m", f"네이버 광고 일지 {today[:4]}-{today[4:6]}-{today[6:]} {a.campaign}", "--", jd], capture_output=True, text=True, encoding="utf-8", errors="replace")
        print("git", "커밋함" if r.returncode == 0 else "커밋할 것 없음/실패 " + (r.stdout + r.stderr).strip()[:120])
    else:
        score(a.campaign, a.brand)


def brief(a):
    """헤르메스 아침 보고 글(텔레그램 한 통 · 숫자는 전부 여기서 센다 · 모델 안 씀 · 노대표 11-30 «읽고 알려주는 직원으로 시작해서, 하나씩 시켜봅시다»).
    밤 점검 끝에 저절로 부른다(손으로 = brief) → docs/naver_ads/<캠페인>/아침보고.json → naver_nightly.py 가 미니PC 로 보냄 → 헤르메스 ad_brief.py 가 08:05 에 보낸다.
    일반 = 상호 낱말이 없는 검색(상호 검색은 광고 없이도 팔린다 · 노대표 11-24). 구매만 센다(장바구니 담기 뺌)."""
    d, jd = home(a.campaign), jdir(a.campaign)
    sc = score(a.campaign, a.brand)
    if not sc:
        return
    base, out = sc
    today = time.strftime("%Y%m%d")
    got = {os.path.basename(f)[-12:-4] for f in glob.glob(d + "/reports/SHOPPINGKEYWORD_DETAIL_*.tsv")}   # 받아 둔 날(비용 0 인 날도 빈 파일로 있다)
    done = [r for r in out if r["day"] < today and r["day"] <= max(got)]
    y = done[-1]
    md = lambda s: f"{s[4:6]}-{s[6:]}"
    won = lambda v: f"{round(v):,}원"
    sm = lambda rs, c, b, m: {"cost": sum(r[c] for r in rs), "buy": sum(r[b] for r in rs), "amt": sum(r[m] for r in rs)}
    L = [f"📊 네이버 광고 아침 보고 · {a.campaign} · {md(y['day'])}까지 자료"]
    bc, bb, ba = y["cost"] - y["gen_cost"], y["buy"] - y["gen_buy"], y["amt"] - y["gen_amt"]
    L.append(f"· {md(y['day'])} 하루 광고비 {won(y['cost'])} → 구매 {y['buy']}건 {won(y['amt'])}")
    L.append(f"   상호 검색 {won(bc)} → {bb}건 {won(ba)} · 일반 검색 {won(y['gen_cost'])} → {y['gen_buy']}건 {won(y['gen_amt'])}")
    g7, g7p = sm(done[-7:], "gen_cost", "gen_buy", "gen_amt"), sm(done[-14:-7], "gen_cost", "gen_buy", "gen_amt")
    L.append(f"· 일반 검색 최근 7일 {won(g7['cost'])} → {g7['buy']}건 {won(g7['amt'])} = {ror(g7)}% (그 전 7일 {ror(g7p)}%)")
    L.append(f"· 14일 성적 전체 {y['ror14']}% · 일반 {y['gen_ror14']}% (목표선 {y['goal14']}% · {y['gen_goal14']}%)")
    hist = [json.loads(x) for x in open(d + "/nightly_log.jsonl", encoding="utf-8") if x.strip()] if os.path.exists(d + "/nightly_log.jsonl") else []
    alog = [json.loads(x) for x in open(d + "/apply_log.jsonl", encoding="utf-8") if x.strip()] if os.path.exists(d + "/apply_log.jsonl") else []
    ch = []
    for h in hist:
        if h.get("day") != today:
            continue
        if h["kind"] == "bid":
            ch.append(f"입찰가 {h['name'][:24]} {h['before']} → {h['after']} ({h.get('why', '')})")
        elif h["kind"] == "pc":
            ch.append(f"PC 비중 {h['before']}% → {h['after']}% ({h.get('why', '')})")
        elif h["kind"] == "media":
            ch.append(f"매체 뺌 {h['name']} ({h.get('why', '')})")
        elif h["kind"] == "budget":
            ch.append(f"하루 예산 {h['before']:,} → {h['after']:,}원")
    for h in alog:
        if h["at"][:10].replace("-", "") == today and h.get("added"):
            ch.append(f"제외 키워드 {len(h['added'])}개 넣음: {', '.join(h['added'])}")
    L.append("🔧 어젯밤 바꾼 것" if ch else "🔧 어젯밤 바꾼 것 없음")
    L += ["· " + c for c in ch]
    warn = []
    if not y["cost"]:
        warn.append(f"{md(y['day'])} 광고비 0원(비즈머니, 예산, 꺼짐 가운데 하나)")
    run = [r for r in done if r["gen_cost"]]
    k = 0
    while k < len(run) and not run[-1 - k]["gen_buy"]:
        k += 1
    if k >= 2:
        warn.append(f"일반 검색 구매 없는 날 {k}일째(광고가 돈 날만 셈)")
    C = json.load(open(d + "/campaign.json", encoding="utf-8"))
    det, conv = rows(d, {g["group"]["nccAdgroupId"] for g in C["groups"]})
    on = {r["day"] for r in det if r["cost"]}
    lastbid = {}
    for h in hist:
        if h.get("kind") == "bid":
            lastbid[h["ad"]] = h
    cut = []
    for ad, h in lastbid.items():
        bdays = sorted(x for x in on if (ymd(h["day"]) - ymd(x)).days in range(1, 15))
        adays = sorted(x for x in on if x > h["day"])
        if len(adays) < 3 or not bdays:
            continue
        clk = lambda ds: sum(r["clk"] for r in det if r["ad"] == ad and r["day"] in ds)
        bnow, anow = clk(set(bdays)) / len(bdays), clk(set(adays)) / len(adays)
        buys = sum(r["n"] for r in conv if r["ad"] == ad and r["buy"] and r["day"] < h["day"])
        if buys and anow < bnow * 0.3:
            cut.append(f"   - {h['name'][:22]}: 하루 클릭 {bnow:.0f} → {anow:.0f}회 ({md(h['day'])} 입찰 {h['before']} → {h['after']} · 내리기 전 구매 {buys}건)")
    if cut:
        warn.append("입찰을 내린 뒤 클릭이 거의 끊긴 상품(엔진은 클릭 100회가 안 차면 다시 따지지 않는다)\n" + "\n".join(cut))
    L.append("⚠ 살필 것" if warn else "⚠ 살필 것 없음")
    L += ["· " + w for w in warn]
    L.append("읽기만 합니다. 광고 설정은 밤 엔진 규칙과 노대표 승인으로만 바뀝니다.")
    txt = "\n".join(L)
    # 상품마다 한 장(헤르메스 ad_product 가 «○○ 광고 어때?»에 그대로 보낸다 · 노대표 11-30 «추천대로» = 2단계 물으면 답하기)
    br = re.compile(a.brand, re.I)
    win = lambda n0, n1: {(ymd(y["day"]) - datetime.timedelta(days=i)).strftime("%Y%m%d") for i in range(n0, n1)}
    w7, w7p, w30 = win(0, 7), win(7, 14), win(0, 30)
    st = lambda v: f"클릭 {v['clk']} · 광고비 {won(v['cost'])} · 구매 {v['buy']}건 {won(v['amt'])} = {ror(v)}%"
    prods = []
    for G in C["groups"]:
        for ad in G["ads"]:
            aid, ref, attr = ad["nccAdId"], ad.get("referenceData") or {}, ad.get("adAttr") or {}
            gen = lambda ds, aid=aid: fold(det, conv, lambda r: 0, lambda r: r["ad"] == aid and r["day"] in ds and not br.search(r["kw"]))[0]
            a7, p7 = gen(w7), gen(w7p)
            t30 = fold(det, conv, lambda r: 0, lambda r, aid=aid: r["ad"] == aid and r["day"] in w30)[0]
            if not (a7["clk"] or p7["clk"] or t30["clk"] or t30["buy"]):
                continue
            name = (ref.get("productTitle") or aid).replace("MD홍 ", "")
            bid = G["group"].get("bidAmt") if attr.get("useGroupBidAmt") else attr.get("bidAmt")
            h = lastbid.get(aid)
            t = [f"📦 {name} · {won(int(float(ref.get('lowPrice') or 0)))} · 입찰 {bid}" + (f" ({md(h['day'])} {h['before']} → {h['after']})" if h else "") + (" · 광고 꺼짐" if ad.get("userLock") else ""),
                 f"· 일반 검색 최근 7일: {st(a7)}", f"· 그 전 7일: {st(p7)}", f"· 30일 전체(상호 검색 포함): {st(t30)}",
                 f"({md(y['day'])}까지 자료 · 구매만 셈 · 읽기만)"]
            prods.append({"name": name, "text": "\n".join(t)})
    import datetime as _dt
    json.dump({"made": _dt.datetime.now().astimezone().isoformat(timespec="seconds"), "campaign": a.campaign, "through": y["day"], "text": txt, "products": prods},
              open(jd + "/아침보고.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(txt)
    return txt


def budget(a):
    """캠페인 하루 예산 바꾸기(노대표 11-25 «15만원으로 낮추자») — 미리보기 기본, --fire 로 넣고 되읽어 일지에 적는다."""
    st, cs = call("/ncc/campaigns")
    camp = next((c for c in (cs if st == 200 else []) if c.get("name") == a.campaign), None)
    if not camp:
        raise SystemExit(f"⛔ 캠페인 없음: {a.campaign} ({st})")
    before, new = camp.get("dailyBudget"), a.amount
    print(f"캠페인 {a.campaign} 하루 예산 {before:,} → {new:,} (예산 사용 {camp.get('useDailyBudget')} · 노출 {camp.get('deliveryMethod')})")
    if not a.fire:
        print("미리보기 — 넣으려면 --fire"); return
    cid = camp["nccCampaignId"]
    st, r = call("/ncc/campaigns/" + cid, {"fields": "budget"}, "PUT",
                 {"nccCampaignId": cid, "customerId": camp.get("customerId"), "dailyBudget": new, "useDailyBudget": True})
    st2, b = call("/ncc/campaigns/" + cid)
    got = (b or {}).get("dailyBudget") if st2 == 200 and isinstance(b, dict) else None
    ok = st == 200 and got == new
    print(f"{'✅' if ok else '⛔'} 되읽기 하루 예산 {got}" + ("" if ok else f" · 응답 {st} {str(r)[:200]}"))
    if not ok:
        raise SystemExit(1)
    logf = home(a.campaign) + "/nightly_log.jsonl"
    open(logf, "a", encoding="utf-8").write(json.dumps({"kind": "budget", "key": "budget", "day": time.strftime("%Y%m%d"), "at": time.strftime("%H:%M"),
                                                         "before": before, "after": new, "why": a.why or ""}, ensure_ascii=False) + "\n")
    journal(a)


def bid(a):
    """상품 하나 입찰가 손으로 바꾸기(노대표 12-05 «파티션히터 … 입찰가를 510에서 700으로») — 미리보기 기본, --fire 로 넣고 되읽어 일지에 적는다.
    밤 엔진은 이 기록을 보고 --cooldown 날 동안 그 상품을 다시 따지지 않는다."""
    st, cs = call("/ncc/campaigns")
    camp = next((c for c in (cs if st == 200 else []) if c.get("name") == a.campaign), None)
    if not camp:
        raise SystemExit(f"⛔ 캠페인 없음: {a.campaign} ({st})")
    hits = []
    for g in call("/ncc/adgroups", {"nccCampaignId": camp["nccCampaignId"]})[1] or []:
        for ad in call("/ncc/ads", {"nccAdgroupId": g["nccAdgroupId"]})[1] or []:
            name = ((ad.get("referenceData") or {}).get("productTitle") or "")
            if a.name in name:
                attr = ad.get("adAttr") or {}
                hits.append((ad, name, g.get("bidAmt") if attr.get("useGroupBidAmt") else attr.get("bidAmt")))
    if len(hits) != 1:
        raise SystemExit(f"⛔ «{a.name}» 상품이 {len(hits)}개: " + " / ".join(n[:30] for _, n, _ in hits))
    ad, name, before = hits[0]
    new = a.amount
    print(f"{name[:40]} 입찰 {before} → {new}")
    if not a.fire:
        print("미리보기 — 넣으려면 --fire"); return
    aid = ad["nccAdId"]
    st, r = call("/ncc/ads/" + aid, {"fields": "adAttr"}, "PUT", {"nccAdId": aid, "type": ad.get("type"), "adAttr": dict(ad.get("adAttr") or {}, bidAmt=new, useGroupBidAmt=False)})
    st2, b = call("/ncc/ads/" + aid)
    got = ((b or {}).get("adAttr") or {}) if st2 == 200 and isinstance(b, dict) else {}
    ok = st == 200 and got.get("bidAmt") == new and not got.get("useGroupBidAmt")
    print(f"{'✅' if ok else '⛔'} 되읽기 입찰 {got.get('bidAmt')}" + ("" if ok else f" · 응답 {st} {str(r)[:200]}"))
    if not ok:
        raise SystemExit(1)
    logf = home(a.campaign) + "/nightly_log.jsonl"
    open(logf, "a", encoding="utf-8").write(json.dumps({"kind": "bid", "key": "bid:" + aid, "ad": aid, "name": name, "day": time.strftime("%Y%m%d"), "at": time.strftime("%H:%M"),
                                                         "before": before, "after": new, "basis": "손으로", "why": a.why or ""}, ensure_ascii=False) + "\n")
    journal(a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pull", "plan", "apply", "nightly", "journal", "budget", "brief", "bid"])
    ap.add_argument("--amount", type=int, help="budget: 새 하루 예산(원) · bid: 새 입찰가(원)")
    ap.add_argument("--name", help="bid: 상품 이름에 든 말(하나만 걸려야 한다)")
    ap.add_argument("--why", help="apply: 까닭(일지에 적힌다)")
    ap.add_argument("--media-clicks", type=int, default=50, help="nightly: 네이버 밖 매체를 빼는 최소 클릭(구매 0건일 때)")
    ap.add_argument("--no-pull", action="store_true", help="nightly: 새로 받지 않고 받아 둔 자료로")
    ap.add_argument("--force", action="store_true", help="nightly: 오늘 이미 돌았어도 다시")
    ap.add_argument("--target-low", type=int, default=300, help="nightly: 이 아래면 입찰을 내린다(광고비 대비 구매 매출 %%)")
    ap.add_argument("--target-high", type=int, default=600, help="nightly: 이 위면 입찰을 올린다")
    ap.add_argument("--cooldown", type=int, default=7, help="nightly: 한 번 고친 뒤 지켜보는 날 수")
    ap.add_argument("--price-ratio", type=float, default=0.5, help="nightly: 광고비가 상품값의 이 비율을 넘도록 안 팔리면 손댄다")
    ap.add_argument("--max-new", type=int, default=10, help="nightly: 하룻밤에 넣는 제외 키워드 수")
    ap.add_argument("--ceil", type=int, default=1500, help="nightly: 입찰가 천장(원)")
    ap.add_argument("--pc-floor", type=int, default=30, help="nightly: PC 비중 바닥(%%)")
    ap.add_argument("--group", help="apply: 광고그룹 이름(그룹이 하나면 생략)")
    ap.add_argument("--add", help="apply: 제외 키워드로 넣을 말(쉼표)")
    ap.add_argument("--drop", help="apply: 제외 키워드에서 뺄 말(쉼표)")
    ap.add_argument("--drop-brand", action="store_true", help="apply: 상호 낱말(--brand)이 든 제외 키워드를 뺀다")
    ap.add_argument("--fire", action="store_true", help="apply: 실제로 넣는다(없으면 미리보기)")
    ap.add_argument("--campaign", required=True)
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--target", type=int, default=500, help="목표 광고비 대비 구매 매출(%%)")
    ap.add_argument("--min-clicks", type=int, default=5, help="제외 후보로 올리는 최소 클릭")
    ap.add_argument("--min-bid-clicks", type=int, default=100, help="입찰가를 따지는 최소 클릭")
    ap.add_argument("--floor", type=int, default=70, help="입찰가 바닥(원)")
    ap.add_argument("--zero-cut", type=float, default=0.5, help="구매 0건 상품에 주는 입찰가 비율")
    ap.add_argument("--brand", default=BRAND, help="상호 낱말(정규식) — 후보에 «상호» 표시")
    ap.add_argument("--show", type=int, default=40)
    a = ap.parse_args()
    {"pull": pull, "plan": plan, "apply": apply, "nightly": nightly, "journal": journal, "budget": budget, "brief": brief, "bid": bid}[a.cmd](a)


if __name__ == "__main__":
    main()
