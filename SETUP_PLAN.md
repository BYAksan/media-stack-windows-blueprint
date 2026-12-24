# SETUP_PLAN.md — Otomatik Kurulum ve Yapılandırma Planı

Bu dosya, repoyu klonlayan bir kullanıcının **herhangi bir yapay zeka CLI aracına** (Codex, Claude Code, Gemini CLI, Antigravity vb.) vererek tüm medya yığınını tek seferde ve eksiksiz kurdurabilmesi için hazırlanmıştır.

> **Kullanıcı için hızlı prompt:**
> *"Bu repodaki `SETUP_PLAN.md` dosyasını oku ve adımları sırayla uygula. Kişisel şifre, hesap veya API anahtarı gereken yerlerde benden iste."*

## Yapay Zeka CLI İçin Kurallar
- Önce kullanıcının ortamında `docker` (Docker Desktop / WSL2) ve `python` (3.10+) erişilebilir olduğunu doğrula.
- Bu dosyada hiçbir gerçek şifre, API anahtarı veya kişisel veri yoktur.
- Uygulamaların ürettiği API anahtarlarını yerel `config.xml` / `settings.json` dosyalarından programatik olarak oku; **asla ekrana, loglara veya git'e yazdırma**.
- Host üzerinden yerel servislere `http://127.0.0.1:<port>` ile, container-arası bağlantılarda Docker servis adlarıyla (`prowlarr`, `transmission`, `radarr`, `sonarr`, `bazarr`, `jellyfin`, `seerr`) eriş.
- `.env` dosyasını asla commit etme.
- Yıkıcı bir işlem yapmadan veya kişisel hesap bilgisi istemeden önce kullanıcıya sor.

---

## Faz 1 — Ortam Dosyası ve Stack Kurulumu
1. Repo kökünde `.env` yoksa `.env.example` dosyasını `.env` olarak kopyala.
2. Kullanıcıdan şu 3 değeri onaylat veya düzenle:
   - `APPDATA_ROOT` (uygulama ayarları klasörü, ör. `C:/MediaStack/AppData`)
   - `DATA_ROOT` (film/dizi/indirme klasörü, ör. `D:/Media` — hardlink için `Vault` ve `Downloads` aynı diskte olmalıdır)
   - `TRANSMISSION_PASS` (güçlü bir şifre)
3. Kurulum betiğini çalıştır:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```
4. 7 container'ın çalıştığını doğrula (`docker ps`):
   - `jellyfin` (`:8096`), `seerr` (`:5055`), `prowlarr` (`:9696`), `transmission` (`:9091`), `radarr` (`:7878`), `sonarr` (`:8989`), `bazarr` (`:6767`).
5. Her uygulamanın config ve API anahtarını oluşturmasını bekle:
   - `${APPDATA_ROOT}/prowlarr/config/config.xml`
   - `${APPDATA_ROOT}/radarr/config/config.xml`
   - `${APPDATA_ROOT}/sonarr/config/config.xml`
   - `${APPDATA_ROOT}/seerr/config/settings.json`

---

## Faz 2 — Transmission Ayarları (`:9091`)
`transmission` container'ını durdur, `${APPDATA_ROOT}/transmission/config/settings.json` içinde şu alanları güncelle (`rpc-username` ve `rpc-password` değerlerine dokunma), sonra container'ı tekrar başlat:

| Anahtar | Değer |
|---|---|
| `download-dir` | `"/downloads/complete"` |
| `incomplete-dir` | `"/downloads/incomplete"` |
| `incomplete-dir-enabled` | `true` |
| `ratio-limit` | `0.0` |
| `ratio-limit-enabled` | `true` |
| `idle-seeding-limit` | `30` |
| `idle-seeding-limit-enabled` | `false` |
| `peer-port` | `51413` |
| `utp-enabled` | `false` |
| `dht-enabled` | `true` |
| `pex-enabled` | `true` |
| `lpd-enabled` | `false` |
| `encryption` | `1` |
| `umask` | `"002"` |

---

## Faz 3 — Prowlarr Indexer'ları ve Uygulama Bağlantıları (`:9696`)
Prowlarr API (`X-Api-Key`) kullanarak:
1. Kullanıcının tercih ettiği / yasal olarak kullanmaya yetkili olduğu indexer'ları eklemesini sağla (`enable: true`, `priority: 25`). *(Gerekiyorsa hangi kaynakları eklemek istediğini kullanıcıya sor.)*
2. **Settings → Apps** altında iki uygulama bağla (`Full Sync`):
   - **Radarr:** `prowlarrUrl: http://prowlarr:9696`, `baseUrl: http://radarr:7878`, Radarr API key
   - **Sonarr:** `prowlarrUrl: http://prowlarr:9696`, `baseUrl: http://sonarr:8989`, Sonarr API key
3. `ApplicationIndexerSync` komutunu tetikleyip indexer'ların Radarr ve Sonarr'a aktarıldığını doğrula.

---

## Faz 4 — Radarr (`:7878`) ve Sonarr (`:8989`) Ayarları
Her ikisinde de API v3 üzerinden uygula:
1. **Root Folder:**
   - Radarr → `/data/Vault/movies`
   - Sonarr → `/data/Vault/series`
2. **Download Client (Transmission):**
   - `host`: `transmission`
   - `port`: `9091`
   - `username` / `password`: `.env` içindeki `TRANSMISSION_USER` / `TRANSMISSION_PASS`
   - `movieCategory` (Radarr): `radarr`
   - `tvCategory` (Sonarr): `tv-sonarr`
3. **2160p Kalite Boyut Limitleri (aşırı büyük 4K sürümleri önlemek için):**
   - Radarr (`HDTV-2160p`, `WEBDL-2160p`, `WEBRip-2160p`, `Bluray-2160p`, `Remux-2160p`) → `maxSize: 240` MB/dk
   - Sonarr (`HDTV-2160p`, `WEBRip-2160p`, `WEBDL-2160p`, `Bluray-2160p`, `Bluray-2160p Remux`) → `maxSize: 240` MB/dk
4. **Media Management:** `copyUsingHardlinks: true`.

---

## Faz 5 — Bazarr Altyazı ve Sync Ayarları (`:6767`)
1. Radarr (`radarr:7878` + API key) ve Sonarr (`sonarr:8989` + API key) bağlantılarını yap.
2. Dil profili oluştur (kullanıcı farklı bir dil isterse ona göre uyarla):
   - Adı: `Türkçe`
   - Kod: `tr` (`hi: false`, `forced: false`, `audio_exclude: false`, `audio_only_include: false`)
   - Varsayılan film ve dizi profili olarak ata (`movie_default_enabled: true`, `serie_default_enabled: true`).
3. `${APPDATA_ROOT}/bazarr/config/config/config.yaml` içinde şu ayarları uygula:
   - **`general`:** `adaptive_searching: true` (`delay: 3w`, `delta: 1w`), `concurrent_jobs: 1`, `minimum_score: 90`, `minimum_score_movie: 70`, `use_embedded_subs: true`, `utf8_encode: true`, `wanted_search_frequency: 6`, `wanted_search_frequency_movie: 6`
   - **`subsync`:** `engine: ffsubsync`, `use_subsync: false`, `concurrent_syncs: 1`, `gss: true`, `no_fix_framerate: true`, `force_audio: false`, `max_offset_seconds: 60`, `quality_max_offset_seconds: 30`, `quality_max_framerate_deviation: 0.1`, `quality_min_score: 0.0`
   - **`opensubtitlescom`:** `include_ai_translated: true`, `include_machine_translated: true`, `use_hash: true`, `hash_only: false`, `skip_hashing: false`
4. Kullanıcıdan kendi **OpenSubtitles.com** kullanıcı adı/şifresini iste (hesabı yoksa ücretsiz açabileceğini belirt) ve kaydet.

---

## Faz 6 — Jellyfin (`:8096`), Seerr (`:5055`) ve Otomasyon
1. **Jellyfin:** Kullanıcıdan yönetici hesabı oluşturmasını iste. İki kütüphane ekle:
   - Filmler → `/data/Vault/movies`
   - Diziler → `/data/Vault/series`
2. **Seerr:**
   - Jellyfin, Radarr (`http://radarr:7878`, root `/data/Vault/movies`) ve Sonarr (`http://sonarr:8989`, root `/data/Vault/series`) bağlantılarını yap.
   - **Settings → Notifications → Webhook:**
     - Enabled: `true`
     - Webhook URL: `http://host.docker.internal:5099/hook`
     - Bildirim tipleri: `Request Pending Approval`, `Request Approved`, `Request Automatically Approved`, `Request Processing Failed`
3. `start-windows.bat` ile `media-hook` (`:5099`) ve web kontrol panelini (`:5100`) başlat.
4. Seerr webhook **Test** butonuna bas ve `logs/media-hook.log` içinde `Received Seerr TEST_NOTIFICATION` satırını doğrula.

---

## Faz 7 — Doğrulama Kontrol Listesi
- [ ] `http://localhost:5100` açılıyor ve 7 servisin durumu görünüyor.
- [ ] `http://localhost:5099/status` yanıt veriyor (`"ok": true`).
- [ ] Prowlarr indexer'ları kullanıcı tarafından eklendi ve Radarr/Sonarr'a senkronize.
- [ ] Radarr ve Sonarr'da `2160p` üst limiti `240 MB/dk`.
- [ ] Bazarr'da `Türkçe` profili varsayılan ve OpenSubtitles bağlı.
- [ ] Seerr webhook testi `logs/media-hook.log` dosyasına düştü.
- [ ] Hiçbir şifre veya API anahtarı ekrana/loglara/repoya yazdırılmadı.
