<div align="center">

<img src="icon/app.png" alt="EMT Translator" width="96" height="96">

# EMT Translator

**Re:Zero Web Novel bölümlerini Gemini API ile Türkçeye çeviren Native Android (Jetpack Compose + Chaquopy) uygulaması.**<br>
*A Native Android (Jetpack Compose + Chaquopy) app that translates Re:Zero Web Novel chapters into Turkish with the Gemini API.*

[![CI](https://github.com/AlimIcten/EMT-Translator/actions/workflows/android.yml/badge.svg?branch=main)](https://github.com/AlimIcten/EMT-Translator/actions/workflows/android.yml)
[![Release](https://img.shields.io/github/v/release/AlimIcten/EMT-Translator)](https://github.com/AlimIcten/EMT-Translator/releases/latest)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
![Kotlin](https://img.shields.io/badge/Kotlin-2.0.21%20%C2%B7%20Compose-7F52FF?logo=kotlin&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%20Chaquopy-3776AB?logo=python&logoColor=white)
![Android](https://img.shields.io/badge/Android-8.0%2B%20%C2%B7%20arm64--v8a-3DDC84?logo=android&logoColor=white)

[Türkçe](#türkçe) · [English](#english)

</div>

---

## Türkçe

EMT Translator; **Witch Cult Translations (İngilizce)** ve **Syosetu (Japonca)** kaynaklarındaki Re:Zero Web Novel bölümlerini Google Gemini API ile Türkçeye çeviren, okuyan ve EPUB 3.0 olarak dışa aktaran **Native Jetpack Compose + Chaquopy Python** tabanlı bir Android uygulamasıdır.

### Ekran Görüntüleri

<div align="center">
<table>
  <tr>
    <td align="center"><img src="assets/screenshots/translate.png" alt="Çeviri" width="210"><br><sub><b>Çeviri</b></sub></td>
    <td align="center"><img src="assets/screenshots/chapters.png" alt="Bölümler" width="210"><br><sub><b>Bölümler (TOC)</b></sub></td>
    <td align="center"><img src="assets/screenshots/library.png" alt="Kütüphane" width="210"><br><sub><b>Kütüphane & Omnibus</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="assets/screenshots/gallery.png" alt="Galeri" width="210"><br><sub><b>İllüstrasyon Galerisi</b></sub></td>
    <td align="center"><img src="assets/screenshots/glossary.png" alt="Sözlük" width="210"><br><sub><b>Sözlük (3.004 Terim)</b></sub></td>
    <td align="center"><sub>4 Re:Zero karakter teması<br><b>Emilia · Rem · Beatrice · Subaru</b></sub></td>
  </tr>
</table>
</div>

### Özellikler

- **Çift kaynaklı çeviri** — WCT (İngilizce) ve Syosetu (Japonca) bölümlerini atomik checkpoint ve kesintiden devam korumasıyla çevirir.
- **Çoklu API anahtarı ve model failover** — Birden fazla Gemini API anahtarı ve öncelik sıralı model listesi; 429/503 durumlarında otomatik yedek modele geçiş ve yerel kota/kullanım özeti.
- **Uygulama içi okuyucu ve EPUB 3.0** — `Literata` tipografili yerel okuyucu (konum hatırlama, `A-`/`A+`, okundu işareti, bağımsız okuyucu teması), harici EPUB okuyucu entegrasyonu ve kapaklı Arc tek cilt (Omnibus) EPUB 3.0 çıktısı.
- **Sözlük zekâsı & AI denetçi** — 3.000+ yerleşik Re:Zero terimi, 131 karakter sesi, WCT Manual of Style senkronizasyonu, bağlamlı oto-sözlük korumaları ve tek tuşla hibrit (kural + Gemini) özel terim denetimi.
- **Re:Zero Wiki illüstrasyon galerisi** — Arc ve Light Novel ciltlerine göre görseller; Coil + disk önbelleği, tam ekran zoom/pan, kaydetme ve paylaşma.
- **Arka planda takip & servisler** — `TranslationForegroundService` (WakeLock + ilerleme bildirimi) ve `UpdateCheckJobService` (`JobScheduler`) ile yeni bölüm bildirimleri.
- **Tam veri yedekleme & yerel tanılama** — Çevrilmiş bölümler, sözlük, okuma durumu ve ayarlar için anahtarsız/SHA-256 doğrulamalı `.zip` yedekleme-geri yükleme; gizlilik dostu yerel çökme kaydı ve sırlarından arındırılmış tanılama raporu paylaşımı.
- **Uygulama içi güvenli güncelleme** — GitHub Releases üzerinden sürüm kontrolü, fail-closed `SHA256SUMS.txt` + APK imza doğrulamalı uygulama içi indirme ve kurulum.
- **4 Re:Zero karakter teması** — Emilia, Rem, Beatrice (Açık Sepya) ve Subaru (OLED Koyu) mat Material 3 paletleri.

### Teknoloji yığını

| Katman | Teknoloji |
|---|---|
| Arayüz & Android | Kotlin 2.0.21, Jetpack Compose (Material 3), Coil 2.7 |
| Çekirdek Motor | Python 3.10 (Chaquopy 16.0.0) |
| Çeviri & Kalite | Google Gemini API, deterministik + hibrit QA |
| HTML ayrıştırma | Beautiful Soup 4 + soupsieve (sabitlenmiş Chaquopy pip) |
| Gizli bilgi saklama | Android Keystore (AES-GCM, `dataExtractionRules` korumalı) |
| Derleme | Gradle 8.9 / AGP 8.7.2, R8 shrink/minify (`arm64-v8a`) |

### Kurulum (Android)

1. [GitHub Releases](https://github.com/AlimIcten/EMT-Translator/releases/latest) sayfasından güncel `EMT_Translator-*-arm64-v8a.apk` dosyasını indirin (**Android 8.0+ / arm64-v8a**).
2. İsteğe bağlı: APK'nın SHA-256 özetini aynı sürümdeki `SHA256SUMS.txt` ile karşılaştırın.
3. APK'yı kurun (gerekirse *Bilinmeyen kaynaklardan yükleme* iznini verin).
4. Uygulamada **Ayarlar** ekranından ücretsiz Google AI Studio Gemini API anahtarınızı ekleyin.

### Geliştirme & Doğrulama

```bash
git clone https://github.com/AlimIcten/EMT-Translator.git
cd EMT-Translator
python3.10 -m venv .buildenv
.buildenv/bin/pip install -r ci/requirements-test.txt

# Tek komutluk Python kalite kapısı (sürüm, Chaquopy pin, sözlük, tam test paketi)
.buildenv/bin/python tools/release_gate.py

# Kotlin JVM sözleşme testleri, Android Lint ve Release APK (arm64-v8a)
cd android_app
./gradlew :app:testDebugUnitTest :app:lintDebug :app:assembleRelease -PemtAbi=arm64-v8a

# Derlenmiş APK güvenlik ve içerik doğrulaması
cd ..
.buildenv/bin/python tools/release_gate.py --skip-tests --apk android_app/app/build/outputs/apk/release/app-release.apk
```

> Release imzalama için `EMT_KEYSTORE_PATH`, `EMT_KEYSTORE_PASSWORD`, `EMT_KEY_ALIAS` ve `EMT_KEY_PASSWORD` ortam değişkenleri desteklenir.

### Proje yapısı

```text
android_app/          Native Jetpack Compose + Chaquopy Android uygulaması (Kotlin/Java/Gradle)
src/                  Paylaşılan Python çekirdeği (scraper, çeviri, sözlük, EPUB, yedekleme, köprü)
tests/                Çevrimdışı Python çekirdek, golden snapshot ve E2E köprü testleri
tools/                Sürüm kalite kapısı (release_gate.py), test runner ve sözlük araçları
ci/                   CI için sabitlenmiş Python test bağımlılıkları
glossary.json         Yerleşik Re:Zero terim sözlüğü (3.000+ terim)
character_voices.json Karakter konuşma tarzları (131 karakter)
```

*(Eski Kivy `v1.4.2` sürümü git geçmişinde `backup/pre-compose-migration-v1.4.2` etiketiyle saklanmaktadır.)*

### Güvenlik ve Lisans

- Güvenlik açıklarını herkese açık issue olarak bildirmeyin; süreç için [SECURITY.md](SECURITY.md) dosyasına bakın.
- [GNU General Public License v3.0](LICENSE) altında lisanslanmıştır.

---

## English

EMT Translator is a **Native Jetpack Compose + Chaquopy Python** Android application that translates Re:Zero Web Novel chapters from **Witch Cult Translations (English)** and **Syosetu (Japanese)** into Turkish using the Google Gemini API, with built-in reading and EPUB 3.0 export.

### Key Features

- **Dual-source translation** with atomic checkpoints, crash recovery, and resume-from-interruption.
- **Multi-key & model failover** with ordered Gemini model fallbacks, 429/503 cooldowns, and local usage tracking.
- **Built-in Reader & EPUB 3.0** (`Literata` typography, position memory, independent reader themes, external EPUB support, and Arc Omnibus builds).
- **Glossary Intelligence & Hybrid AI Auditor** (3,000+ Re:Zero terms, 131 character voices, WCT Manual of Style sync, and deterministic + Gemini custom term audit).
- **Illustration Gallery**, **background chapter checks** (`JobScheduler`), **secret-free `.zip` backup/restore**, **local crash diagnostics**, and **fail-closed SHA-256 + signature-verified in-app updates**.

### Development

```bash
python3.10 -m venv .buildenv
.buildenv/bin/pip install -r ci/requirements-test.txt
.buildenv/bin/python tools/release_gate.py
(cd android_app && ./gradlew :app:testDebugUnitTest :app:lintDebug :app:assembleRelease -PemtAbi=arm64-v8a)
```

Licensed under [GNU General Public License v3.0](LICENSE). See [SECURITY.md](SECURITY.md) for responsible disclosure.
