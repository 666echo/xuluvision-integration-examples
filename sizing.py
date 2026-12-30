"""Estimate a single site's RK3588 fleet. No device access or outbound requests."""

import argparse
from dataclasses import asdict, dataclass
import json


@dataclass(frozen=True)
class Tier:
    channels: int
    push_channels: int


TIERS = (Tier(4, 4), Tier(8, 8), Tier(16, 12), Tier(24, 12))
SERVER_CHANNELS = (64, 128, 256, 512)


@dataclass(frozen=True)
class Plan:
    analyze: int
    push: int
    count: int
    tier: Tier
    per_box: int
    per_push: int
    server_channels: int | None


def _ceil(n: int, d: int) -> int:
    return (n + d - 1) // d


def size_site(analyze: int, push: int = 0) -> Plan:
    """Choose the fewest identical boxes, breaking ties by smaller tier.

    Each pushed stream belongs to one of the analyzed channels. Assign the
    pushed channels first, then fill the remaining slots with analysis only.
    """
    if type(analyze) is not int or not 1 <= analyze <= 9999:
        raise ValueError("分析路数必须是 1 至 9999 之间的整数")
    if type(push) is not int or not 0 <= push <= analyze:
        raise ValueError("推流路数必须是 0 到分析路数之间的整数")

    def rank(tier: Tier) -> tuple[int, int]:
        count = max(_ceil(analyze, tier.channels), _ceil(push, tier.push_channels))
        return count, tier.channels

    tier = min(TIERS, key=rank)
    count, _ = rank(tier)
    server = next((n for n in SERVER_CHANNELS if n >= analyze), None)
    return Plan(analyze, push, count, tier, _ceil(analyze, count), _ceil(push, count), server)


def main() -> None:
    parser = argparse.ArgumentParser(description="旭鹿 RK3588 AI 监控盒子选型（按单个现场）")
    parser.add_argument("analyze", type=int, help="同时分析的摄像头路数")
    parser.add_argument("push", type=int, nargs="?", default=0, help="其中需要输出标注视频的路数，默认 0")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()
    try:
        plan = size_site(args.analyze, args.push)
    except ValueError as exc:
        parser.error(str(exc))

    if args.json:
        print(json.dumps(asdict(plan)))
        return

    print(f"分析 {plan.analyze} 路，其中标注推流 {plan.push} 路")
    print(f"参考配置：{plan.count} 台 × {plan.tier.channels} 路")
    print(f"均分后单台最多分配：分析 {plan.per_box} 路，推流 {plan.per_push} 路")
    if plan.server_channels:
        print(f"集中部署可对照 {plan.server_channels} 路服务器，推流能力另核。")
    else:
        print("超出单台服务器参考档位，需分组评估。")
    print("仅按路数估算，需用项目码流和算法组合试机。")


if __name__ == "__main__":
    main()
