"""Create the small Gemini review archive from the checked-in Phase 2.5 revision."""

from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
METRICS = "artifacts/development/v25_ranking_metrics.json"
PYTEST = "artifacts/verification/pytest.txt"
FILES = (
    "artifacts/development/v25_ranking_report.md",
    METRICS,
    "artifacts/development/v25_lot_audit.md",
    "artifacts/development/v2_ranking_report.md",
    "artifacts/verification/revenue_data_quality.md",
    PYTEST,
    "artifacts/verification/environment.txt",
    "TODO.md",
    "ROADMAP.md",
    "configs/phase1.toml",
    "src/data_collector/monthly_revenue.py",
    "src/ml_dataset/ranking_dataset.py",
    "src/ml_dataset/ranking_dataset_v25.py",
    "src/models/rankers.py",
    "src/portfolio/ranking_audit.py",
    "src/portfolio/ranking_audit_v25.py",
    "src/portfolio/topk_vol_managed.py",
    "src/strategies/clenow_momentum.py",
    "src/twquant/config.py",
    "src/twquant/analytics.py",
    "src/twquant/engine.py",
    "src/twquant/market.py",
    "src/twquant/settlement.py",
    "src/twquant/sources.py",
    "scripts/run_phase25.py",
    "scripts/package_phase25_review.py",
    "tests/test_phase25_revenue_and_60d.py",
    "notebooks/train_ranker_colab.ipynb",
    "requirements-ranking.txt",
    "requirements.txt",
)


def git(*args):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={ROOT.as_posix()}", *args], cwd=ROOT
    )


def summary(revision, branch, report, tests):
    a, b = (report["tracks"][key] for key in ("A", "B"))
    protocol = report["protocol"]
    lines = [
        "# Phase 2.5｜Gemini 審查摘要", "",
        f"Git `{revision}` · 分支 `{branch}` · pytest **{tests} passed**",
        f"快照 `{protocol['bundle']['snapshot']}`，回放 {protocol['first_session']} 至 {protocol['last_session']}。"
        "2024 年起資料維持封存。", "",
        "| 策略 | Track A 300 萬淨報酬 | Track B 1,000 萬淨報酬 |",
        "|---|---:|---:|",
    ]
    for name in a["performance"]:
        left, right = (t["sensitivity"]["10"][name] for t in (a, b))
        lines.append(f"| {name} | {left:+.4%} | {right:+.4%} |")
    lines += ["", "表中隨機控制採 100 種子的精確樣本分位。", "", "## 高價整張", ""]
    for key, track in (("A", a), ("B", b)):
        lots = track["lot_audit"]["all"]
        lines.append(f"- Track {key} 的 {lots['observations']:,} 筆 Top 8 觀測中，"
                     f"{lots['cap_block']} 筆單張超 20% 上限，入選且超限 {lots['selected_cap_block']} 筆。"
                     f"只有硬上限造成無法買入 {lots['cap_only']} 筆，硬上限使可買張數減半 {lots['cap_only_severe']} 筆，"
                     f"低於目標配置一張 {lots['target_weight_block']} 筆。")
    lines += ["", "## ZIP 內容", "", *[f"- `{name}`" for name in ("SUMMARY.md", *FILES)]]
    return ("\n".join(lines) + "\n").encode("utf-8-sig")


def main():
    revision = git("rev-parse", "HEAD").decode("ascii").strip()
    branch = git("branch", "--show-current").decode("utf-8").strip()
    if branch != "main":
        raise ValueError("Package the committed Phase 2.5 main revision")
    entries = {name: git("show", f"{revision}:{name}") for name in FILES}
    passed = re.search(r"(\d+) passed", entries[PYTEST].decode("utf-8-sig"))
    if not passed or int(passed[1]) < 81:
        raise ValueError("The committed pytest log does not show a passing regression run")
    report = json.loads(entries[METRICS])
    entries = {"SUMMARY.md": summary(revision, branch, report, int(passed[1])), **entries}
    payload = BytesIO()
    with ZipFile(payload, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, contents in entries.items():
            archive.writestr(name, contents)
    if payload.tell() > 5 * 1024 * 1024:
        raise ValueError("Review ZIP exceeded 5 MiB")
    output = ROOT / "artifacts" / "review" / "phase25_gemini_handoff.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload.getvalue())
    with ZipFile(output) as archive:
        if archive.testzip() is not None or tuple(archive.namelist()) != tuple(entries):
            raise ValueError("Review ZIP contents failed verification")
    print(f"{output} ({output.stat().st_size:,} bytes, {len(entries)} files)")


if __name__ == "__main__":
    main()
