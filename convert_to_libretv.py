import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# 默认保留的直播源（来自你的 LibreTV 模板）
DEFAULT_LIVE_SOURCES = [
    {
        "name": "国内电视 · IPTV-org",
        "url": (
            "https://iptv-org.github.io/"
            "iptv/countries/cn.m3u"
        ),
    },
    {
        "name": "港澳台及海外 · YueChan",
        "url": (
            "https://raw.githubusercontent.com/"
            "YueChan/Live/main/GNTV.m3u"
        ),
    },
]

# 成人源关键词，按需增删
ADULT_KEYWORDS = (
    "福利",
    "伦理",
    "成人",
    "18+",
    "禁片",
    "涩",
    "av",
)


def is_adult_source(item: dict[str, Any]) -> bool:
    """判断是否为成人源"""
    tags = item.get("tags") or []
    parts = [
        str(item.get("name", "")),
        str(item.get("description", "")),
        " ".join(str(t) for t in tags),
    ]
    text = " ".join(parts).lower()
    return any(kw in text for kw in ADULT_KEYWORDS)


def normalize_api_url(raw_url: str) -> str:
    """去掉接口末尾多余斜杠"""
    url = raw_url.strip()
    if len(url) > 8 and url.endswith("/"):
        return url.rstrip("/")
    return url


def find_latest_monitor_file(data_dir: Path) -> Path:
    """查找最新的监控输出 JSON"""
    candidates = list(data_dir.glob("monitor_*.json"))
    for name in ("latest.json", "resources.json"):
        p = data_dir / name
        if p.exists():
            candidates.append(p)
    if candidates:
        return max(
            candidates,
            key=lambda p: p.stat().st_mtime,
        )
    existing = [p.name for p in data_dir.glob("*.json")]
    raise FileNotFoundError(
        f"未在 {data_dir} 找到监控 JSON，已有: {existing}"
    )


def convert_ziyuanzu_to_libretv(
    raw_data: dict[str, Any],
    only_alive: bool = True,
) -> dict[str, Any]:
    """将 ziyuanzu 监控 JSON 转为 LibreTV 格式"""
    resources = raw_data.get("resources") or []
    valid_items: list[tuple[float, dict[str, Any]]] = []

    for item in resources:
        if not isinstance(item, dict):
            continue
        api = normalize_api_url(str(item.get("api") or ""))
        if not api:
            continue

        health = item.get("health") or {}
        if "is_alive" in health:
            alive = health.get("is_alive") is True
        else:
            alive = item.get("status") == "ok"
        if only_alive and not alive:
            continue

        lat = health.get("response_time_ms")
        if lat is None:
            lat = item.get("responseTime")
        is_num = isinstance(lat, (int, float))
        sort_key = float(lat) if is_num else float("inf")
        valid_items.append((sort_key, item))

    valid_items.sort(key=lambda pair: pair[0])

    sources: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for _, item in valid_items:
        api = normalize_api_url(str(item["api"]))
        if api in seen_urls:
            continue
        seen_urls.add(api)

        entry: dict[str, Any] = {
            "name": str(item.get("name") or api).strip(),
            "url": api,
        }
        link = str(item.get("link") or "").strip()
        if link:
            entry["detail"] = link
        entry["isAdult"] = is_adult_source(item)
        sources.append(entry)

    ts = str(raw_data.get("timestamp") or "")
    tz_cn = timezone(timedelta(hours=8))
    today_cn = datetime.now(tz_cn).strftime("%Y-%m-%d")
    snap_date = ts[:10] if len(ts) >= 10 else today_cn

    return {
        "name": "LibreTV 双源合集",
        "version": 2,
        "snapshotDate": snap_date,
        "preparedDate": today_cn,
        "upstreamCommits": {},
        "sources": sources,
        "liveSources": DEFAULT_LIVE_SOURCES,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="将 ziyuanzu JSON 转为 LibreTV 格式"
    )
    parser.add_argument(
        "-i",
        "--input",
        help="输入 JSON 文件路径",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="docs/libretv.json",
        help="输出 LibreTV JSON 路径",
    )
    parser.add_argument(
        "--include-dead",
        action="store_true",
        help="是否包含离线源",
    )
    args = parser.parse_args()

    data_dir = Path("docs/data")
    if args.input:
        in_path = Path(args.input)
    else:
        in_path = find_latest_monitor_file(data_dir)

    raw_text = in_path.read_text(encoding="utf-8")
    raw_data = json.loads(raw_text)
    converted = convert_ziyuanzu_to_libretv(
        raw_data,
        only_alive=not args.include_dead,
    )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_text = json.dumps(
        converted,
        ensure_ascii=False,
        indent=2,
    )
    out_path.write_text(out_text, encoding="utf-8")
    count = len(converted["sources"])
    print(f"转换完成: {in_path} -> {out_path} ({count}条)")


if __name__ == "__main__":
    main()
