"""
一键发版脚本：递增版本号 → PyInstaller 打包 → 生成分发目录 → 压缩 zip。

用法（在项目根目录执行）：
    python build_release.py --feature DirectAPI          # 递增次版本号，如 1.5 → 1.6
    python build_release.py --feature DirectAPI --set 2.0  # 指定版本号

分发目录 / zip 命名规则：功能名-v版本号，例如 DirectAPI-v2.0

产物：
    {功能}-v{版本}/LingxingOrderTool.exe
    {功能}-v{版本}/config/config.json     （干净模板，auth-token 留空）
    {功能}-v{版本}/使用说明.md
    {功能}-v{版本}.zip
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "version.py"
SPEC_FILE = ROOT / "lingxing_order_tool.spec"
EXE_PATH = ROOT / "dist" / "LingxingOrderTool.exe"
README_PATH = ROOT / "使用说明.md"


def read_version() -> str:
    text = VERSION_FILE.read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit("version.py 中未找到 __version__")
    return m.group(1)


def write_version(version: str) -> None:
    text = VERSION_FILE.read_text(encoding="utf-8")
    text = re.sub(r'__version__\s*=\s*"[^"]+"', f'__version__ = "{version}"', text)
    VERSION_FILE.write_text(text, encoding="utf-8")


def bump(version: str) -> str:
    """次版本号 +1：1.0 → 1.1；主版本号不变。"""
    parts = version.split(".")
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) > 1 else 0
    return f"{major}.{minor + 1}"


def clean_config() -> dict:
    """生成干净配置模板：auth-token 等凭证留空，由使用者在【配置】页填写。"""
    return {
        "mode": "api",
        "lingxing_batch_size": 100,
        "lingxing_order_url": "https://gw.lingxingerp.com/amz-order/api/order/OrderList",
        "lingxing_auth_token": "",
        "lingxing_company_id": "",
        "lingxing_uid": "",
        "lingxing_zid": "",
        "lingxing_env_key": "SAAS-12",
        "lingxing_version": "3.9.3.3.0.040",
        "cdp_port": 9222,
        "chrome_executable": "",
        "chrome_user_data_dir": "",
        "lingxing_order_page_url": "https://erp.lingxing.com/erp/orderList",
        "api_base_url": "",
        "api_token": "",
        "api_update_path": "/orders/status",
        "request_timeout_sec": 60.0,
        "batch_delay_sec": 0.5,
        "last_excel_path": "",
        "output_excel_path": "",
    }


def _skip_dir(rel: Path) -> bool:
    """跳过构建产物与历史分发包目录（分发包命名：功能-v版本）。"""
    if any(part in ("build", "dist", "venv", "__pycache__") for part in rel.parts):
        return True
    return bool(rel.parts and re.fullmatch(r".+-v\d+\.\d+", rel.parts[0]))


def strip_bom() -> None:
    """去掉 .py 文件头部的单个/重复 UTF-8 BOM（编辑器保存时可能重复添加，会导致语法错误）。"""
    bom = b"\xef\xbb\xbf"
    for f in ROOT.rglob("*.py"):
        rel = f.relative_to(ROOT)
        if _skip_dir(rel):
            continue
        data = f.read_bytes()
        if not data.startswith(bom):
            continue
        f.write_bytes(data[len(bom):].lstrip(bom))
        print(f"  已清理 BOM: {rel}")


def syntax_check() -> None:
    """打包前语法预检：任何 .py 语法错误直接中止发版，避免产出坏 exe。"""
    import py_compile

    print("[0/4] 语法预检 ...")
    strip_bom()
    for f in ROOT.rglob("*.py"):
        rel = f.relative_to(ROOT)
        if _skip_dir(rel):
            continue
        try:
            py_compile.compile(str(f), doraise=True)
        except py_compile.PyCompileError as exc:
            raise SystemExit(f"语法错误，发版中止：\n{exc}")


def build_exe() -> None:
    syntax_check()
    print("[1/4] PyInstaller 打包中 ...")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", str(SPEC_FILE), "--clean", "--noconfirm"],
        cwd=ROOT,
        check=True,
    )
    if not EXE_PATH.is_file():
        raise SystemExit(f"打包失败：未生成 {EXE_PATH}")


def make_release_folder(version: str, feature: str) -> Path:
    name = f"{feature}-v{version}"
    print(f"[2/4] 生成分发目录 {name}")
    release_dir = ROOT / name
    if release_dir.exists():
        shutil.rmtree(release_dir)
    (release_dir / "config").mkdir(parents=True, exist_ok=True)

    shutil.copy2(EXE_PATH, release_dir / "LingxingOrderTool.exe")
    if README_PATH.is_file():
        shutil.copy2(README_PATH, release_dir / "使用说明.md")
    (release_dir / "config" / "config.json").write_text(
        json.dumps(clean_config(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return release_dir


def make_zip(release_dir: Path) -> Path:
    print(f"[3/4] 压缩 {release_dir.name}.zip")
    zip_path = ROOT / f"{release_dir.name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in release_dir.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(ROOT))
    return zip_path


def main() -> None:
    args = sys.argv[1:]
    current = read_version()
    feature = "OrderSearch"
    if "--feature" in args:
        idx = args.index("--feature")
        try:
            feature = args[idx + 1]
        except IndexError:
            raise SystemExit("--feature 后需要跟功能名，如 --feature DirectAPI")
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", feature):
            raise SystemExit("功能名只能包含字母、数字、下划线、点和短横线")
    if "--set" in args:
        idx = args.index("--set")
        try:
            version = args[idx + 1]
        except IndexError:
            raise SystemExit("--set 后需要跟版本号，如 --set 2.0")
        if not re.fullmatch(r"\d+\.\d+", version):
            raise SystemExit("版本号格式应为 x.y，如 2.0")
    else:
        version = bump(current)

    print(f"版本号：{current} → {version}")
    write_version(version)

    build_exe()
    release_dir = make_release_folder(version, feature)
    zip_path = make_zip(release_dir)

    size_mb = zip_path.stat().st_size / 1024 / 1024
    print("[4/4] 完成")
    print(f"  目录：{release_dir}")
    print(f"  压缩包：{zip_path}  ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
