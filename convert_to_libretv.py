import argparse
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

# 默认保留的直播源（来自你的 LibreTV 模板）
DEFAULT_LIVE_SOURCES = [
    {
        "name": "国内电视 · IPTV-org",
        "url": "https://iptv-org.github.io/iptv/countries/cn.m3u",
    },
    {
        "name": "港澳台及海外 · YueChan",
        "url": "https://raw.githubusercontent.com/YueChan/Live/main/GNTV.m3u",
    },
]

# 用于识别成人源的常见关键词，按需增删
ADULT_KEYWORDS = ("")


def is_adult_source(item: dict[str, Any]) -> bool:
    """根据名称、描述和标签粗略判断是否属于成人源"""
    tags = item.get("tags") or []
    text = " ".join([
        str(item.get("name", "")),
        str(item.get("description", "")),
        " ".join(str(t) for t in tags),
    ]).lower()
    return any(kw in text for kw in ADULT_KEYWORDS)


def normalize_api_url(raw_url: str) -> str:
    """规范化采集接口地址，去除多余末尾斜杠（保留根路径斜杠）"""
    url = raw_url.strip()
    if len(url) > 8 and url.endswith("/"):
        return url.rstrip("/")
    return url


def find_latest_monitor_file(data_dir: Path) -> Path:
    """自动查找最新的 monitor_*.json 或 latest.json"""
    latest = data_dir / "latest.json"
    if latest.exists():
        return latest
    candidates = sorted(
        data_dir.glob("monitor_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(f"在 {data_dir} 中未找到 latest.json 或 monitor_*.json")
    return candidates[0]


def convert_ziyuanzu_to_libretv(
    raw_data: dict[str, Any],
    only_alive: bool = True,
) -> dict[str, Any]:
    """将 ziyuanzu 监控输出 JSON 转换为 LibreTV 订阅格式"""
    resources = raw_data.get("resources") or []

    # 过滤可用站点并按响应延迟升序排序
    valid_items: list[tuple[float, dict[str, Any]]] = []
    for item in resources:
        if not isinstance(item, dict):
            continue
        api = normalize_api_url(str(item.get("api") or ""))
        if not api:
            continue

        health = item.get("health") or {}
        is_alive = health.get("is_alive") is True or item.get("status") == "ok"
        if only_alive and not is_alive:
            continue

        latency = health.get("response_time_ms")
        if latency is None:
            latency = item.get("responseTime")
        sort_key = float(latency) if isinstance(latency, (int, float)) else float("inf")
        valid_items.append((sort_key, item))

    valid_items.sort(key=lambda pair: pair[0])

    # 构造并按 URL 去重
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

    # 提取快照日期与当前北京时间
    timestamp = str(raw_data.get("timestamp") or "")
    tz_cn = timezone(timedelta(hours=8))
    today_cn = datetime.now(tz_cn).strftime("%Y-%m-%d")
    snapshot_date = timestamp[:10] if len(timestamp) >= 10 else today_cn

    return {
        "name": "LibreTV 双源合集",
        "version": 2,
        "snapshotDate": snapshot_date,
        "preparedDate": today_cn,
        "upstreamCommits": {},
        "sources": sources,
        "liveSources": DEFAULT_LIVE_SOURCES,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="将 ziyuanzu JSON 转换为 LibreTV 格式")
    parser.add_argument("-i", "--input", help="输入 JSON 文件路径（默认自动查找 docs/data
    下最新文件）")
    parser.add_argument("-o", "--output", default="docs/libretv.json", help="输出 LibreTV JSON
    路径")
    parser.add_argument("--include-dead", action="store_true", help="是否包含离线源")
    args = parser.parse_args()

    input_path = Path(args.input) if args.input else find_latest_monitor_file(Path("docs/data"))
    raw_data = json.loads(input_path.read_text(encoding="utf-8"))

    converted = convert_ziyuanzu_to_libretv(raw_data, only_alive=not args.include_dead)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(converted, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"转换完成: {input_path} -> {output_path}（共 {len(converted['sources'])} 条可用源）")


if __name__ == "__main__":
    main()
