<p align="center">
  <img src="assets/banner.svg" alt="Media Stack — Windows Blueprint" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D4?style=for-the-badge&logo=windows&logoColor=white" alt="Windows" />
  <img src="https://img.shields.io/badge/Docker-Compose%20%2B%20WSL2-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/Auto--Sleep-20%20min-10B981?style=for-the-badge" alt="Auto-Sleep" />
  <img src="https://img.shields.io/badge/Dependencies-Zero-6366F1?style=for-the-badge" alt="Zero Dependencies" />
</p>

<p align="center">
  <strong>Windows (Docker Desktop + WSL2)</strong> için hafif, otomatik uyku/uyandırma destekli ve kendi web kontrol paneline sahip 7 servislik medya yığını şablonu.
</p>

---

## Öne Çıkan Özellikler

| Özellik | Açıklama |
|---|---|
| **Tek Compose Dosyası** | `Jellyfin`, `Seerr`, `Prowlarr`, `Transmission`, `Radarr`, `Sonarr` ve `Bazarr` tek çatı altında. |
| **Aşamalı Uyandırma (`media-hook`)** | Seerr talebi geldiğinde önce `Prowlarr` + `Transmission` hazır olur, ardından `Radarr` + `Sonarr` + `Bazarr` uyanır. |
| **Akıllı Uyku Koruması** | Aktif indirme, kuyruk veya Bazarr altyazı senkronu varsa uyumaz; boşta **20 dk** kalınca 5 servisi kapatır. |
| **Sade Web Paneli (`:5100`)** | Ek paket gerektirmeyen Python `stdlib` + vanilla HTML/JS arayüzü; servis kontrolü, RAM, disk ve canlı loglar. |
| **Otomatik Kurulum** | [SETUP_PLAN.md](SETUP_PLAN.md) ile herhangi bir yapay zeka CLI aracına indexer, kalite limiti ve Türkçe altyazı ayarlarını tek seferde kurdurabilirsin. |

---

## Kontrol Paneli Önizlemesi

<p align="center">
  <img src="assets/panel-preview.svg" alt="Media Stack Control Panel Preview" width="100%" />
</p>

---

## Mimari & Yaşam Döngüsü

```mermaid
flowchart LR
    U[Kullanıcı / TV] --> JF["Jellyfin :8096<br/>(Sürekli Açık)"]
    U --> SR["Seerr :5055<br/>(Sürekli Açık)"]
    SR -- "Webhook /hook" --> MH["media-hook :5099"]
    UI["Kontrol Paneli :5100"] --> MH
    MH -- "1. Aşama" --> PR["Prowlarr :9696"]
    MH -- "1. Aşama" --> TR["Transmission :9091"]
    MH -- "2. Aşama" --> RD["Radarr :7878"]
    MH -- "2. Aşama" --> SN["Sonarr :8989"]
    MH -- "2. Aşama" --> BZ["Bazarr :6767"]
```

```mermaid
stateDiagram-v2
    [*] --> Beklemede: Jellyfin + Seerr açık
    Beklemede --> Asama1: Seerr talebi / Uyandır
    Asama1 --> Asama2: Prowlarr & Transmission hazır
    Asama2 --> Aktif: İndirme / Kuyruk / Bazarr sync
    Aktif --> Aktif: Sayaç sıfırlanır
    Aktif --> Beklemede: 20 dk boşta kalırsa otomatik uyku
```

---

## Gereksinimler

- **Windows 10 / 11** + **Docker Desktop** (`WSL2` backend aktif)
- **Python 3.10+** (`PATH`'e ekli — herhangi bir `pip` paketi gerekmez)

---

## Hızlı Başlangıç

```powershell
# 1. Ortam ayar şablonunu kopyala ve kendi klasör/şifre bilgilerini düzenle
Copy-Item .env.example .env

# 2. İlk kurulum (klasörleri oluşturur, container'ları başlatır)
powershell -ExecutionPolicy Bypass -File .\setup.ps1

# 3. Günlük başlatma (Jellyfin, Seerr, media-hook ve kontrol paneli)
.\start-windows.bat
```

> **İpucu:** `Downloads` ve `Vault` aynı diskte (`DATA_ROOT` altında) olmalıdır; böylece indirme tamamlandığında kopyalama yerine anında **hardlink** çalışır.

### Servis Adresleri

| Servis | Port | Mod | Görev |
|---|---|---|---|
| **Kontrol Paneli** | [`localhost:5100`](http://localhost:5100) | Yerel | Durum, RAM, disk, uyandır/uyut, log |
| **Jellyfin** | [`localhost:8096`](http://localhost:8096) | Sürekli açık | Film ve dizi oynatıcı |
| **Seerr** | [`localhost:5055`](http://localhost:5055) | Sürekli açık | Keşif ve talep arayüzü |
| **Radarr** | [`localhost:7878`](http://localhost:7878) | Otomatik | Film yönetimi |
| **Sonarr** | [`localhost:8989`](http://localhost:8989) | Otomatik | Dizi yönetimi |
| **Bazarr** | [`localhost:6767`](http://localhost:6767) | Otomatik | Türkçe altyazı & sync |
| **Prowlarr** | [`localhost:9696`](http://localhost:9696) | Otomatik | Indexer yönetimi |
| **Transmission** | [`localhost:9091`](http://localhost:9091) | Otomatik | BitTorrent istemcisi |

Tüm servisleri kapatmak için **`stop-windows.bat`** çalıştır.

Windows açılışında otomatik başlamasını istersen `start-windows.bat` kısayolunu `Win + R` → `shell:startup` klasörüne bırakabilirsin.

---

## Otomatik Yapılandırma (Yapay Zeka CLI)

Container'lar ayağa kalktıktan sonra [SETUP_PLAN.md](SETUP_PLAN.md) dosyasını kullandığın yapay zeka CLI aracına (Codex, Claude Code, Gemini CLI, Antigravity vb.) vererek Transmission, Prowlarr bağlantıları, Radarr/Sonarr (`2160p` → `240 MB/dk`), Bazarr (`Türkçe` profili + `ffsubsync`) ve Seerr webhook ayarlarını tek seferde kurdurabilirsin:

> *"Bu repodaki `SETUP_PLAN.md` dosyasını oku ve adımları sırayla uygula. Kişisel şifre, hesap veya API anahtarı gereken yerlerde benden iste."*

---

## Proje Yapısı

```text
media-stack-windows-blueprint/
├── assets/
│   ├── banner.svg               # README hero banner
│   └── panel-preview.svg        # Kontrol paneli önizlemesi
├── panel/
│   └── index.html               # Web kontrol paneli arayüzü
├── scripts/
│   ├── media-hook.py            # Seerr webhook + aşamalı uyandırma + oto-uyku
│   └── media-panel.py           # Kontrol paneli backend (Python stdlib)
├── SETUP_PLAN.md                # Otomatik yapılandırma planı
├── docker-compose.yml           # 7 servis tek compose dosyasında
├── setup.ps1                    # İlk kurulum betiği
├── start-windows.bat            # Başlatıcı
└── stop-windows.bat             # Durdurucu
```

---

<sub>Bu proje yalnızca kişisel medya yönetimi ve otomasyon şablonu amaçlıdır; yerel telif yasalarına ve üçüncü taraf hizmet koşullarına uymak kullanıcının sorumluluğundadır.</sub>
