"""웹 대시보드(equity_research_dashboard)의 기업데이터 > 내부자 거래 화면으로 내보내기.

    python site_export.py <저장소>/dashboard/insider

viewer/ 화면과 데이터를 복사하되, 기업 파일(cdata)에서 종가 배열은 뺀다.
웹에서는 증시데이터가 이미 올려 두는 종목차트 파일(markets/charts/<코드>.js)로 차트를 그리므로
같은 종가를 두 번 올릴 필요가 없다(기업 파일 17MB → 6MB 안팎).
"""
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VIEWER = ROOT / "viewer"
PAGES = ["trades.html", "gifts.html", "bulk.html", "company.html", "common.js", "common.css"]


STAMP = re.compile(r'"generated_at":"[^"]*","range":\[[^\]]*\],')


def put(dst: Path, text: str) -> None:
    """생성 시각·조회 기간만 다르면 다시 쓰지 않는다(공시가 없는 날 기업 파일 1,400여 개가 커밋되지 않게)."""
    if dst.exists() and STAMP.sub("", dst.read_text(encoding="utf-8"), count=1) == STAMP.sub("", text, count=1):
        return
    dst.write_text(text, encoding="utf-8")


def strip_prices(src: Path, dst: Path) -> None:
    s = src.read_text(encoding="utf-8")
    head, body = s.split("=", 1)
    d = json.loads(body.rstrip().rstrip(";"))
    p = d.pop("prices", None) or {}
    if p.get("mcap") and p.get("c"):
        d["shares"] = round(p["mcap"] / p["c"][-1])   # 시총은 웹 차트의 최신 종가 × 주식수로 다시 계산
    put(dst, head + "=" + json.dumps(d, ensure_ascii=False, separators=(",", ":")) + ";\n")


def copy_pages(out: Path) -> None:
    """공용 파일 주소에 내용 해시를 붙인다: 바뀐 메뉴·모양이 브라우저 캐시 때문에 늦게 보이지 않게."""
    for f in PAGES:
        if not f.endswith(".html"):
            shutil.copy2(VIEWER / f, out / f)
            continue
        b = (VIEWER / f).read_bytes()
        for c in ("common.js", "common.css"):
            v = hashlib.md5((VIEWER / c).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:8]
            b = b.replace(f'"{c}"'.encode(), f'"{c}?v={v}"'.encode())
        (out / f).write_bytes(b)


def export(out: Path) -> None:
    (out / "data").mkdir(parents=True, exist_ok=True)
    cdir = out / "cdata"
    cdir.mkdir(exist_ok=True)
    copy_pages(out)
    for f in ("main.js", "bulk.js"):
        put(out / "data" / f, (VIEWER / "data" / f).read_text(encoding="utf-8"))
    n, idx = 0, []
    for f in sorted((VIEWER / "cdata").glob("*.js")):
        if f.name == "index.js":
            continue
        strip_prices(f, cdir / f.name)
        n += 1
        s = f.read_text(encoding="utf-8")
        d = json.loads(s.split("=", 1)[1].rstrip().rstrip(";"))
        idx.append([d["code"], (d.get("corp") or [d["code"]])[0]] + ([d["meta"]["range"][0]] if "old" in d else []))
    (cdir / "index.js").write_text("window.CIDX=" + json.dumps(idx, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    keep = {f"{r[0]}.js" for r in idx} | {"index.js"}
    for f in cdir.glob("*.js"):
        if f.name not in keep:
            f.unlink()   # 조회 기간에서 빠진 기업
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"내보냄: {out} · 기업 파일 {n}개 · 합계 {size / 1e6:.1f}MB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    export(Path(sys.argv[1]))
