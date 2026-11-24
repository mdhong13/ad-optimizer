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
import argparse, base64, collections, datetime, glob, hashlib, hmac, io, json, os, re, sys, time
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
        rk = []
        for x in (tg if st2 == 200 and isinstance(tg, list) else []):
            if x.get("targetTp") == "RESTRICT_KEYWORD_TARGET" and isinstance(x.get("target"), list):
                rk = [{"keyword": k.get("keyword"), "type": k.get("type"), "targetId": x.get("nccTargetId")} for k in x["target"]]
        groups.append({"group": g, "ads": ads if st == 200 else [], "restricted": rk})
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
    open(d + "/apply_log.jsonl", "a", encoding="utf-8").write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "target": tgt["nccTargetId"], "before": now, "dropped": gone, "added": new}, ensure_ascii=False) + "\n")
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pull", "plan", "apply"])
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
    ap.add_argument("--floor", type=int, default=100, help="입찰가 바닥(원)")
    ap.add_argument("--zero-cut", type=float, default=0.5, help="구매 0건 상품에 주는 입찰가 비율")
    ap.add_argument("--brand", default=BRAND, help="상호 낱말(정규식) — 후보에 «상호» 표시")
    ap.add_argument("--show", type=int, default=40)
    a = ap.parse_args()
    {"pull": pull, "plan": plan, "apply": apply}[a.cmd](a)


if __name__ == "__main__":
    main()
