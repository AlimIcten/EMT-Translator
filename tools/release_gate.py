#!/usr/bin/env python3
"""Single-command release quality gate for EMT Translator.

Checks in order:
1. Version synchronization across src/__init__.py, buildozer.spec, and android_app/app/build.gradle.kts
2. Bytecode compilation (compileall)
3. Production glossary.json audit (0 issues required)
4. Full offline test suite (tools/run_tests.py: 0 failures, 0 errors — including golden snapshots & E2E)
5. Optional --apk <path>: verifies bundled assets/emt_seed/{glossary,character_voices}.json and 0 audit issues.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.clean_glossary import audit_glossary_data


def _extract_versions() -> dict[str, tuple[str, str]]:
    init_text = (ROOT / "src" / "__init__.py").read_text(encoding="utf-8")
    m_init = re.search(r'^__version__\s*=\s*"([^"]+)"', init_text, re.M)

    spec_text = (ROOT / "buildozer.spec").read_text(encoding="utf-8")
    m_spec_v = re.search(r"^version\s*=\s*([^\s#]+)", spec_text, re.M)
    m_spec_c = re.search(r"^android\.numeric_version\s*=\s*(\d+)", spec_text, re.M)

    gradle_text = (ROOT / "android_app" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    m_gr_v = re.search(r'versionName\s*=\s*"([^"]+)"', gradle_text)
    m_gr_c = re.search(r"versionCode\s*=\s*(\d+)", gradle_text)

    return {
        "src/__init__.py": (m_init.group(1) if m_init else "", ""),
        "buildozer.spec": (m_spec_v.group(1) if m_spec_v else "", m_spec_c.group(1) if m_spec_c else ""),
        "build.gradle.kts": (m_gr_v.group(1) if m_gr_v else "", m_gr_c.group(1) if m_gr_c else ""),
    }


def _check_versions() -> None:
    vers = _extract_versions()
    names = {v[0] for v in vers.values()}
    codes = {v[1] for k, v in vers.items() if k != "src/__init__.py"}
    if len(names) != 1 or "" in names or len(codes) != 1 or "" in codes:
        raise SystemExit(f"[FAIL] Sürüm uyumsuzluğu: {vers}")
    print(f"[OK] Sürüm uyumlu: v{next(iter(names))} (versionCode={next(iter(codes))})")


def _run_step(label: str, cmd: list[str], env: dict[str, str]) -> None:
    print(f"[RUN] {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env)
    if proc.returncode != 0:
        raise SystemExit(f"[FAIL] {label} (exit={proc.returncode})")
    print(f"[OK] {label}")


def _check_apk(apk_path: Path) -> None:
    if not apk_path.is_file():
        raise SystemExit(f"[FAIL] APK bulunamadı: {apk_path}")
    with zipfile.ZipFile(apk_path) as zf:
        names = set(zf.namelist())
        for req in ("assets/emt_seed/glossary.json", "assets/emt_seed/character_voices.json"):
            if req not in names:
                raise SystemExit(f"[FAIL] APK içinde eksik seed dosyası: {req}")
        gl_data = json.loads(zf.read("assets/emt_seed/glossary.json").decode("utf-8"))
        issues = audit_glossary_data(gl_data)
        total_issues = sum(len(v) for v in issues.values())
        if total_issues != 0:
            raise SystemExit(f"[FAIL] APK içindeki glossary.json denetim bulgusu ({total_issues}): {issues}")
        cats = ("characters", "locations", "abilities", "terms", "honorifics")
        total_terms = sum(len(gl_data.get(c, {})) for c in cats)
        if total_terms < 2800:
            raise SystemExit(f"[FAIL] APK seed glossary beklenenden küçük: {total_terms}")
        voices = json.loads(zf.read("assets/emt_seed/character_voices.json").decode("utf-8"))
        voice_count = len(voices.get("characters", []))
        if voice_count < 100:
            raise SystemExit(f"[FAIL] APK seed character_voices beklenenden küçük: {voice_count}")
    size_mb = apk_path.stat().st_size / (1024 * 1024)
    print(f"[OK] APK doğrulandı: {apk_path.name} ({size_mb:.1f} MB, {total_terms} terim, {voice_count} karakter sesi, 0 bulgu)")


def main() -> int:
    parser = argparse.ArgumentParser(description="EMT Translator tek komutluk sürüm kalite kapısı")
    parser.add_argument("--apk", type=Path, default=None, help="İsteğe bağlı: derlenmiş APK doğrulaması")
    parser.add_argument("--quick", action="store_true", help="Yalnız kritik snapshot + E2E + sözlük testlerini koş")
    args = parser.parse_args()

    py = str(ROOT / ".buildenv" / "bin" / "python")
    if not Path(py).is_file():
        py = sys.executable

    env = dict(os.environ)
    env["KIVY_NO_CONSOLELOG"] = "1"
    env.setdefault("KIVY_HOME", "/tmp/emt-gate-kivy")

    _check_versions()
    _run_step("Bytecode derleme (compileall)", [py, "-m", "compileall", "-q", "main.py", "src", "service", "tests", "tools"], env)
    _run_step("Ana sözlük kalite denetimi", [py, "tools/clean_glossary.py", "--audit"], env)

    with tempfile.TemporaryDirectory(prefix="emt-gate-") as tmp:
        report_path = str(Path(tmp) / "report.json")
        if args.quick:
            for pat in (
                "test_golden_snapshots.py",
                "test_glossary_audit.py",
                "test_glossary_quality.py",
                "test_wct_mos.py",
                "test_e2e_bridge_pipeline.py",
                "test_android_bridge.py",
            ):
                _run_step(f"Test ({pat})", [py, "tools/run_tests.py", "--pattern", pat, "--report", report_path], env)
        else:
            _run_step("Tam çevrimdışı test paketi", [py, "tools/run_tests.py", "--report", report_path], env)

    if args.apk is not None:
        _check_apk(args.apk)

    print("\n=== RELEASE GATE: TÜM KONTROLLER GEÇTİ ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
