#!/usr/bin/env python3
"""Single-command release quality gate for EMT Translator (Native Jetpack Compose + Chaquopy).

Checks in order:
1. Version synchronization across src/__init__.py and android_app/app/build.gradle.kts (plus buildozer.spec if present)
2. Chaquopy pip dependency version pinning in android_app/app/build.gradle.kts
3. Bytecode compilation (compileall)
4. Production glossary.json audit (0 issues required)
5. Full offline Python test suite (tools/run_tests.py: 0 failures, 0 errors, no unexpected skips)
6. Optional --with-gradle: runs ./android_app/gradlew :app:testDebugUnitTest :app:lintDebug
7. Optional --apk <path>: verifies Compose APK seed assets, 0 glossary issues, secret-free packaging,
   pinned certifi presence, signature block, and 64-bit ELF alignment diagnostics.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.clean_glossary import audit_glossary_data

_API_KEY_RE = re.compile(rb"AIza[0-9A-Za-z_-]{25,}")
_FORBIDDEN_APK_NAMES = (
    ".env",
    "user_settings.json",
    "gemini_api_key.enc",
    "user_glossary.json",
    "read_status.json",
    "resume_cursor.json",
    "release_tracker.json",
    "emt_dev_hooks.py",
    "emt_dev_hooks.pyc",
)
_FORBIDDEN_APK_PREFIXES = ("checkpoints/", "assets/emt_seed/checkpoints/")


def _extract_versions() -> dict[str, tuple[str, str]]:
    init_text = (ROOT / "src" / "__init__.py").read_text(encoding="utf-8")
    m_init = re.search(r'^__version__\s*=\s*"([^"]+)"', init_text, re.M)

    gradle_text = (ROOT / "android_app" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    m_gr_v = re.search(r'versionName\s*=\s*"([^"]+)"', gradle_text)
    m_gr_c = re.search(r"versionCode\s*=\s*(\d+)", gradle_text)

    versions: dict[str, tuple[str, str]] = {
        "src/__init__.py": (m_init.group(1) if m_init else "", ""),
        "build.gradle.kts": (m_gr_v.group(1) if m_gr_v else "", m_gr_c.group(1) if m_gr_c else ""),
    }
    spec_path = ROOT / "buildozer.spec"
    if spec_path.is_file():
        spec_text = spec_path.read_text(encoding="utf-8")
        m_spec_v = re.search(r"^version\s*=\s*([^\s#]+)", spec_text, re.M)
        m_spec_c = re.search(r"^android\.numeric_version\s*=\s*(\d+)", spec_text, re.M)
        versions["buildozer.spec"] = (
            m_spec_v.group(1) if m_spec_v else "",
            m_spec_c.group(1) if m_spec_c else "",
        )
    return versions


def _check_versions() -> None:
    vers = _extract_versions()
    names = {v[0] for v in vers.values()}
    codes = {v[1] for k, v in vers.items() if k != "src/__init__.py"}
    if len(names) != 1 or "" in names or len(codes) != 1 or "" in codes:
        raise SystemExit(f"[FAIL] Sürüm uyumsuzluğu: {vers}")
    print(f"[OK] Sürüm uyumlu: v{next(iter(names))} (versionCode={next(iter(codes))})")


def _check_chaquopy_pins() -> dict[str, str]:
    gradle_text = (ROOT / "android_app" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    m_pip = re.search(r"pip\s*\{([^}]*)\}", gradle_text, re.S)
    if not m_pip:
        raise SystemExit("[FAIL] android_app/app/build.gradle.kts içinde chaquopy pip bloğu bulunamadı.")
    installs = re.findall(r'install\(\s*"([^"]+)"\s*\)', m_pip.group(1))
    if not installs:
        raise SystemExit("[FAIL] chaquopy pip bloğu boş.")
    pinned: dict[str, str] = {}
    unpinned: list[str] = []
    for spec in installs:
        if "==" not in spec:
            unpinned.append(spec)
        else:
            pkg, ver = spec.split("==", 1)
            pinned[pkg.strip().lower()] = ver.strip()
    if unpinned:
        raise SystemExit(f"[FAIL] Sürümü sabitlenmemiş Chaquopy pip paketleri: {unpinned}")
    print(f"[OK] Chaquopy pip sürümleri sabit: {pinned}")
    return pinned


def _run_step(label: str, cmd: list[str], env: dict[str, str], cwd: Path = ROOT) -> None:
    print(f"[RUN] {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(cwd), env=env)
    if proc.returncode != 0:
        raise SystemExit(f"[FAIL] {label} (exit={proc.returncode})")
    print(f"[OK] {label}")


def _elf64_min_load_align(blob: bytes) -> int | None:
    if len(blob) < 64 or blob[:4] != b"\x7fELF" or blob[4] != 2 or blob[5] != 1:
        return None
    e_phoff = struct.unpack_from("<Q", blob, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", blob, 54)
    if e_phentsize < 56 or e_phoff + e_phentsize * e_phnum > len(blob):
        return None
    aligns: list[int] = []
    for idx in range(e_phnum):
        off = e_phoff + idx * e_phentsize
        p_type = struct.unpack_from("<I", blob, off)[0]
        if p_type == 1:  # PT_LOAD
            p_align = struct.unpack_from("<Q", blob, off + 48)[0]
            aligns.append(p_align)
    return min(aligns) if aligns else None


def _extract_apk_sig_block(apk_bytes: bytes) -> bytes:
    """Return raw APK Signing Block v2/v3 bytes if present, else empty bytes."""
    magic = b"APK Sig Block 42"
    pos = apk_bytes.rfind(magic)
    if pos < 24:
        return b""
    # 8 bytes before magic hold the block size (excluding the leading 8-byte size field).
    try:
        block_size = struct.unpack_from("<Q", apk_bytes, pos - 8)[0]
    except struct.error:
        return b""
    block_end = pos + len(magic)
    block_start = block_end - block_size - 8
    if block_start < 0 or block_start >= block_end:
        return b""
    return apk_bytes[block_start:block_end]


def _detect_debug_signer(
    apk_path: Path,
    names: set[str],
    zf: zipfile.ZipFile,
    apk_bytes: bytes = b"",
) -> tuple[bool, str]:
    """Detect Android Debug keystore signing across v1 (JAR) and v2/v3 (APK Sig Block)."""
    import shutil

    apksigner = shutil.which("apksigner")
    if apksigner:
        proc = subprocess.run(
            [apksigner, "verify", "--print-certs", str(apk_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout:
            if "CN=Android Debug" in proc.stdout or "Android Debug" in proc.stdout:
                return True, "CN=Android Debug"
            for line in proc.stdout.splitlines():
                if "certificate DN:" in line:
                    return False, line.strip()

    keytool = shutil.which("keytool")
    if keytool:
        proc = subprocess.run(
            [keytool, "-printcert", "-jarfile", str(apk_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout:
            if "CN=Android Debug" in proc.stdout:
                return True, "CN=Android Debug"
            for line in proc.stdout.splitlines():
                if line.strip().startswith("Owner:"):
                    return False, line.strip()

    for n in names:
        if n.startswith("META-INF/") and n.endswith((".RSA", ".DSA", ".EC")):
            raw = zf.read(n)
            if b"Android Debug" in raw:
                return True, "CN=Android Debug"

    sig_block = _extract_apk_sig_block(apk_bytes or apk_path.read_bytes())
    if sig_block:
        if b"Android Debug" in sig_block:
            return True, "CN=Android Debug"
        return False, "v2/v3 release certificate"

    return False, "unknown"


def _check_apk(apk_path: Path, pinned_pip: dict[str, str], *, require_release_signing: bool = False) -> None:
    if not apk_path.is_file():
        raise SystemExit(f"[FAIL] APK bulunamadı: {apk_path}")
    with zipfile.ZipFile(apk_path) as zf:
        names = set(zf.namelist())
        for req in ("assets/emt_seed/glossary.json", "assets/emt_seed/character_voices.json"):
            if req not in names:
                raise SystemExit(f"[FAIL] APK içinde eksik seed dosyası: {req}")

        # 1. Seed glossary & character voices validation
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

        # 2. Forbidden private files & API key leak scan (including nested Chaquopy .imy zips)
        certifi_ver = pinned_pip.get("certifi", "")
        certifi_found = False
        elf64_total = 0
        elf64_under_16k: list[str] = []

        for entry_name in sorted(names):
            low = entry_name.lower()
            base = Path(entry_name).name.lower()
            if base in _FORBIDDEN_APK_NAMES or any(low.startswith(p) for p in _FORBIDDEN_APK_PREFIXES):
                raise SystemExit(f"[FAIL] APK içinde yasaklı özel dosya tespit edildi: {entry_name}")

            if entry_name.endswith(".so") and "arm64-v8a/" in entry_name:
                blob = zf.read(entry_name)
                min_align = _elf64_min_load_align(blob)
                if min_align is not None:
                    elf64_total += 1
                    if min_align < 16384:
                        elf64_under_16k.append(f"{entry_name} (align={min_align})")

            if entry_name.endswith((".json", ".txt", ".xml", ".py")):
                raw = zf.read(entry_name)
                if _API_KEY_RE.search(raw):
                    raise SystemExit(f"[FAIL] APK içinde API anahtarı deseni sızıntısı: {entry_name}")

            if entry_name.startswith("assets/chaquopy/") and entry_name.endswith(".imy"):
                import io
                with zipfile.ZipFile(io.BytesIO(zf.read(entry_name))) as inner:
                    for inner_name in inner.namelist():
                        inner_base = Path(inner_name).name.lower()
                        if inner_base in _FORBIDDEN_APK_NAMES:
                            raise SystemExit(f"[FAIL] Chaquopy paketinde yasaklı dosya: {entry_name}!{inner_name}")
                        if certifi_ver and f"certifi-{certifi_ver}.dist-info/" in inner_name:
                            certifi_found = True
                        if inner_name.endswith((".py", ".json", ".txt")):
                            if _API_KEY_RE.search(inner.read(inner_name)):
                                raise SystemExit(
                                    f"[FAIL] Chaquopy paketinde API anahtarı sızıntısı: {entry_name}!{inner_name}"
                                )

        if certifi_ver and not certifi_found:
            raise SystemExit(f"[FAIL] APK Chaquopy paketinde sabitlenen certifi=={certifi_ver} doğrulanamadı.")

        # 3. APK signature presence & release-signer check
        has_v1_sig = any(n.startswith("META-INF/") and n.endswith((".RSA", ".DSA", ".EC")) for n in names)
        apk_bytes_tail = apk_path.read_bytes()
        has_v2_sig = b"APK Sig Block 42" in apk_bytes_tail
        if not (has_v1_sig or has_v2_sig):
            raise SystemExit("[FAIL] APK imzasız görünüyor (v1 veya v2/v3 imza bloğu bulunamadı).")
        is_debug_signed, signer_summary = _detect_debug_signer(apk_path, names, zf, apk_bytes=apk_bytes_tail)
        if require_release_signing and (is_debug_signed or signer_summary == "unknown"):
            raise SystemExit(
                "[FAIL] --require-release-signing etkin ancak APK geçerli bir release anahtarıyla imzalanmamış "
                f"(tespit: {signer_summary})."
            )

    size_mb = apk_path.stat().st_size / (1024 * 1024)
    print(
        f"[OK] APK doğrulandı: {apk_path.name} ({size_mb:.1f} MB, {total_terms} terim, "
        f"{voice_count} karakter sesi, 0 bulgu, 0 sır sızıntısı, certifi=={certifi_ver}, "
        f"imzalı={'v2/v3' if has_v2_sig else 'v1'}, ELF64={elf64_total})"
    )
    if is_debug_signed:
        print("[WARN] APK Android Debug sertifikasıyla imzalanmış (dağıtım öncesi EMT_KEYSTORE_* önerilir).")
    elif signer_summary != "unknown":
        print(f"[OK] İmzalayan: {signer_summary}")
    if elf64_under_16k:
        print(f"[INFO] 16 KB ELF hizalama notu (Chaquopy/third-party .so): {len(elf64_under_16k)}/{elf64_total} < 16384")


def main() -> int:
    parser = argparse.ArgumentParser(description="EMT Translator tek komutluk sürüm kalite kapısı")
    parser.add_argument("--apk", type=Path, default=None, help="İsteğe bağlı: derlenmiş Compose APK doğrulaması")
    parser.add_argument(
        "--require-release-signing",
        action="store_true",
        help="APK debug sertifikasıyla imzalanmışsa kapıyı başarısız say",
    )
    parser.add_argument("--quick", action="store_true", help="Yalnız kritik snapshot + E2E + sözlük testlerini koş")
    parser.add_argument("--skip-tests", action="store_true", help="Python test paketini atla (ör. yalnız APK kapısı)")
    parser.add_argument("--with-gradle", action="store_true", help="Gradle :app:testDebugUnitTest ve :app:lintDebug çalıştır")
    parser.add_argument("--report", type=Path, default=None, help="Test raporunu bu yola da kaydet")
    args = parser.parse_args()

    py = str(ROOT / ".buildenv" / "bin" / "python")
    if not Path(py).is_file():
        py = sys.executable

    env = dict(os.environ)
    env["KIVY_NO_CONSOLELOG"] = "1"
    env.setdefault("KIVY_HOME", "/tmp/emt-gate-kivy")

    _check_versions()
    pinned_pip = _check_chaquopy_pins()

    compile_targets = [t for t in ("main.py", "src", "service", "tests", "tools") if (ROOT / t).exists()]
    _run_step("Bytecode derleme (compileall)", [py, "-m", "compileall", "-q", *compile_targets], env)
    _run_step("Ana sözlük kalite denetimi", [py, "tools/clean_glossary.py", "--audit"], env)

    if not args.skip_tests:
        with tempfile.TemporaryDirectory(prefix="emt-gate-") as tmp:
            report_path = str(args.report) if args.report is not None else str(Path(tmp) / "report.json")
            if args.report is not None:
                args.report.parent.mkdir(parents=True, exist_ok=True)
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
                rep = json.loads(Path(report_path).read_text(encoding="utf-8"))
                unexpected_skips = [
                    s for s in rep.get("skipped", [])
                    if "DiskFullTests" not in str(s.get("test", ""))
                ]
                if unexpected_skips:
                    raise SystemExit(f"[FAIL] Beklenmeyen atlanan testler: {unexpected_skips}")

    if args.with_gradle:
        gradlew = ROOT / "android_app" / "gradlew"
        _run_step(
            "Gradle Kotlin birim testleri & Android Lint",
            [str(gradlew), ":app:testDebugUnitTest", ":app:lintDebug", "-PemtAbi=arm64-v8a", "--no-daemon"],
            env,
            cwd=ROOT / "android_app",
        )

    if args.apk is not None:
        _check_apk(args.apk, pinned_pip, require_release_signing=args.require_release_signing)

    print("\n=== RELEASE GATE: TÜM KONTROLLER GEÇTİ ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
