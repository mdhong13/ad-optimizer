# -*- coding: utf-8 -*-
"""naver_nightly.py — 윈도우 작업 스케줄러가 매일 밤 부르는 손잡이(창 없이 돈다).
네이버 쇼핑검색 광고 밤 점검을 캠페인마다 한 번씩 돌린다: 어제까지 받기 → 결과 확인 → 고칠 것 넣기 → 되읽기 → 일지, 성적표.
    작업 이름 = QCat_NaverAd_Nightly · 기록 = data/naver_engine/nightly_task.log · 일지 = docs/naver_ads/<캠페인>/일지.md
캠페인을 더하려면 CAMPAIGNS 에 이름을 적는다."""
import os, re, subprocess, sys, time

CAMPAIGNS = ["AP 벌크그룹"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(os.path.dirname(sys.executable), "python.exe")
os.makedirs(os.path.join(ROOT, "data", "naver_engine"), exist_ok=True)
with open(os.path.join(ROOT, "data", "naver_engine", "nightly_task.log"), "a", encoding="utf-8") as log:
    for c in CAMPAIGNS:
        log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {c}\n"); log.flush()
        r = subprocess.run([PY if os.path.exists(PY) else sys.executable, "-X", "utf8", os.path.join(ROOT, "scripts", "naver_shop_engine.py"), "nightly", "--campaign", c, "--fire"] + sys.argv[1:],
                           stdout=log, stderr=subprocess.STDOUT, cwd=ROOT, env=dict(os.environ, PYTHONUTF8="1"), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log.write(f"===== 끝 {time.strftime('%H:%M:%S')} exit {r.returncode}\n")
        # 헤르메스 아침 보고 글을 미니PC 로(노대표 11-30 «읽고 알려주는 직원으로 시작해서, 하나씩 시켜봅시다») → WSL /mnt/c/Users/livec/naver_ad_brief.json → ad_brief.py 가 08:05 에 텔레그램
        bf = os.path.join(ROOT, "docs", "naver_ads", re.sub(r"[^\w가-힣]+", "_", c), "아침보고.json")
        if c == CAMPAIGNS[0] and os.path.exists(bf):
            scp = r"C:\Windows\System32\OpenSSH\scp.exe"
            p = subprocess.run([scp if os.path.exists(scp) else "scp", "-q", "-o", "ConnectTimeout=20", "-o", "BatchMode=yes", bf, "minipc:naver_ad_brief.json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            log.write(f"아침 보고 글 → 미니PC {'보냄' if p.returncode == 0 else '실패 ' + (p.stdout + p.stderr).strip()[:200]}\n")
