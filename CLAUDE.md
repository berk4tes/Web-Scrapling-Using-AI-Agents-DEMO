# AI-Powered Opportunity Finder — CLAUDE.md

## Proje Özeti

Öğrencilerin burs, fellowship ve staj fırsatlarını bulmalarına yardımcı olan bir Python/Streamlit uygulaması. Kullanıcının profilinden (yaş, milliyet, alan, aradığı fırsat türü) yola çıkarak:
1. Claude AI ile arama sorguları üretir
2. 4 fırsat sitesini kazır
3. Her fırsatı Claude ile 1-10 arasında puanlar ve kullanıcıya sunar

## Kurulum & Çalıştırma

```bash
pip install -r requirements.txt
streamlit run app.py
```

**API Key:** Sidebar'dan girilir, proje dizinindeki `.api_key` dosyasına kaydedilir.
Alternatif: `ANTHROPIC_API_KEY` environment variable.

## Mimari

3 modül, temiz sorumluluk ayrımı:

```
app.py        — Streamlit UI, form, sonuç render, pipeline orkestrasyon
scraper.py    — Web scraping (Scrapling), site konfigürasyonları, detay sayfası parse
analyzer.py   — Claude API: sorgu üretimi, fırsat puanlama
```

**Veri akışı:**
```
Kullanıcı profili
  → analyzer.extract_search_queries()    # Claude: 3 sorgu üretir
  → scraper.search_opportunities_multi() # 4 site × 3 sorgu, dedup
  → scraper.scrape_detail()              # Her link için deadline/desc/elig
  → app.is_valid()                       # Spam ve geçmiş tarih filtresi
  → analyzer.score_opportunity()         # Claude: 1-10 puan + açıklama
  → UI render (High/Medium/Low)
```

## Desteklenen Siteler

| Site | Domain | URL Yapısı |
|------|--------|-----------|
| OpportunityDesk | opportunitydesk.org | `/?s={query}`, `/page/{n}/?s={query}` |
| OpportunitiesCircle | opportunitiescircle.com | `/?s={query}`, `/page/{n}/?s={query}` |
| AfterSchoolAfrica | afterschoolafrica.com | `/?s={query}`, `/page/{n}/?s={query}` |
| Scholars4Dev | scholars4dev.com | `/?s={query}`, `/page/{n}/?s={query}` |

`year_in_url` flag'i: OpportunityDesk ve OpportunitiesCircle URL'lerinde `/2024/` gibi yıl geçiyor, eski sonuçları elemek için kullanılıyor.

## Model

**`claude-haiku-4-5-20251001`** — Tüm Claude çağrılarında bu model kullanılıyor.

> **Değiştirme.** Sorgu üretimi ve puanlama döngüsünde çok sayıda API çağrısı yapılıyor. Haiku, maliyet/hız dengesi için bilinçli seçildi.

## Arama Modları

### ⚡ Quick Search (AI Agent)
- Claude, kullanıcı profilinden **3 farklı arama sorgusu** üretir
- 3 sorgu `ThreadPoolExecutor` ile **paralel** çalışır → her biri 4 sitede aranır
- Sonuçlar URL bazında deduplicate edilir (thread-safe: post-merge dedup)
- Detay sayfaları Quick Search içinde `scrape_detail()` ile ayrıca çekilir

### 🔍 Full Scan (Pipeline)
- 4 sitenin **ana sayfası** (ve varsa sonraki sayfalar) taranır
- Sorgu yok; sitede ne varsa alınır → daha kapsamlı ama yavaş
- Detay sayfaları `scrape_all()` içinde zaten çekilir (Step 1'de tamamlanır)

**Per-site limit** slider'ı her iki modda da her site başına kaç sonuç getirileceğini kontrol eder.

## Kritik Kısıtlamalar

### Güvenlik
- **`.api_key` dosyasını asla commit etme.** `.gitignore`'a eklenmiş ama dikkat et.
- `opportunities.json` ve `results.json` geçici çalışma dosyaları; versiyon kontrolüne dahil edilmemeli.

### Bağımlılıklar
- **`scrapling==0.4.1` — sürümü değiştirme.** Listing extraction ve detay scraping mantığı bu sürümün API'sine göre yazılmış. Sürüm değişirse `_extract_listings()` ve `scrape_detail()` kırılır.

### Spam Filtresi (`app.py` + `scraper.py`)
- `_ROUNDUP_PATTERN` regex'i roundup/liste postlarını eliyor. Yeni pattern eklerken dikkat: çok geniş bir regex gerçek fırsatları da eleyebilir.
- `_is_roundup()` ve `is_valid_link()` birlikte çalışıyor; birini değiştirirsen diğerini test et.
- İlk pattern `^\d+\+?\s+(\w+\s+){0,2}(keyword)` — sayı ile keyword arasında 0-2 kelime toleransı var. "20 Hot Job..." ve "These 6 countries..." gibi başlıkları yakalar.
- `_SPAM_PHRASES` (`app.py`) — sadece `description[:400]`'de aranır (eligibility dahil edilmez; aggregator sitelerin footer/sidebar metinleri false positive yaratırdı).

### Skor Kapsülleme Kuralları (`analyzer.py`)
`score_opportunity()` prompt'undaki bu kurallar korunmalı:
- **Ülke belirsizse → maks 6 puan.** Reason "-> Check the opportunity link directly to verify country eligibility." ile bitmeli.
- **Alan uyuşmazlığı → maks 3 puan.** Fırsatın eligible field listesinde öğrencinin alanı yoksa.
- **Açık kısıtlama (ülke/cinsiyet/yaş) → 1-2 puan.**

Bu kurallar prompt injection değil, intentional design kararı — dokunma.

### Detay Scraping Stratejileri (`scraper.py`)
`scrape_detail()` iki strateji kullanıyor:
1. `<strong>` tagında "deadline" arar
2. Ham HTML'de `Deadline:` yakınında tarih regex'i arar

Eligibility için de iki strateji var:
1. `<h1-5>` başlığı (`eligib|who can apply|requirements`) altındaki blok
2. Paragraf içinde eligibility keyword arama

Sıra ve fallback mantığı önemli — değiştirirken tüm 4 siteyi test et.

## Sıradaki Feature

Bilinen kısıtlar (bug değil):
- Quick Search geniş alanlarda (CS, Engineering) 100+ saniye sürebilir — `scrape_detail` döngüsü sıralı
- Full Scan profil bağımsız scrape yaptığı için kişiselleştirme zayıf; ana sayfada ne varsa onu getirir
- Skorlar çoğunlukla 6'da takılıyor — eligibility cap kuralı sık tetikleniyor (intentional design)

## Test Artefaktları

`testler/` klasöründe örnek çıktı dosyaları var:
- `testler/quick test.txt` — Quick Search örnek çalışma çıktısı
- `testler/ful scan.txt` — Full Scan örnek çalışma çıktısı

Bu dosyalar referans/regression için; kod değişikliği sırasında silme.

`test_runner.py` — 8 farklı profil × 2 mod otomatik test scripti. Çalıştırmak için:
```bash
PYTHONIOENCODING=utf-8 python test_runner.py > test_output.txt 2>&1
```
Sonuçlar `test_results.json`'a kaydedilir.
