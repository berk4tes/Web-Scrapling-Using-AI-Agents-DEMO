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

---

## Geliştirme Geçmişi — Yapılan Değişiklikler

Bu bölüm, proje üzerinde yapılan tüm geliştirme ve hata düzeltmelerini kronolojik olarak belgeler.

---

### 1. Roundup/Liste Filtresi Genişletmesi — `scraper.py` `_ROUNDUP_PATTERN`

**Problem:**
Quick Search sonuçlarında gerçek fırsat olmayan içerikler çıkıyordu:
- `"Harvard University Free Online Courses 2026"` → 10/10 puan aldı (online kurs listesi, başvuru gerektirmiyor)
- `"IELTS Preparation Guide for Beginners"` → 6/10 puan aldı (rehber yazısı, fırsat değil)

Bu içerikler `_ROUNDUP_PATTERN` tarafından yakalanmıyordu çünkü mevcut pattern burs/fellowship agregat yazılarına odaklıydı; kurs listeleri ve rehber yazıları kapsanmıyordu.

**Kök Neden:**
`_ROUNDUP_PATTERN` başlangıçta yalnızca sayısal listeler (`"33 Scholarships..."`) ve agregat başlıklara (`"Top 10 Fully Funded..."`) odaklıydı. Eğitim içerik kategorileri (kurs listeleri, hazırlık rehberleri) kapsam dışıydı.

**Çözüm:**
`_ROUNDUP_PATTERN` sonuna 4 yeni regex satırı eklendi:

```python
r'|\bfree\s+online\s+courses?\b'     # "Harvard Free Online Courses 2026"
r'|\bonline\s+courses?\s+\d{4}\b'   # "Online Courses 2026"
r'|\bpreparation\s+guide\b'          # "IELTS Preparation Guide for Beginners"
r'|\bbeginners?\s+guide\b'           # "A Beginner's Guide to..."
```

**Tasarım Kararları:**
- `free online courses` spesifik tutuldu → `online program` veya `online fellowship` gibi meşru başlıklar etkilenmiyor
- `re.IGNORECASE` zaten mevcut olduğundan tekrar eklenmedi
- `_SPAM_PHRASES` (description bazlı filtre) değiştirilmedi — bu değişiklik yalnızca title bazlı filtreye uygulandı

**Doğrulama Testleri:**
```
"Harvard University Free Online Courses 2026"  → _is_roundup() = True  ✓ (engellendi)
"IELTS Preparation Guide for Beginners 2026"   → _is_roundup() = True  ✓ (engellendi)
"Online Courses 2026"                          → _is_roundup() = True  ✓ (engellendi)
"Google Student Researcher Internship 2026"    → _is_roundup() = False ✓ (geçti)
"KAUST International Internship 2026"          → _is_roundup() = False ✓ (geçti)
```

---

### 2. Bileşik Deadline String'lerinde Parse Hatası Düzeltmesi — `app.py` `parse_deadline()`

**Problem:**
`"ICSP Scholarships at University of Oregon"` fırsatı, deadline'ları geçmiş olmasına rağmen sonuçlarda görünmeye devam ediyordu:
- Deadline: `"15 January 2026 (admission) / 13 February 2026 (scholarship application)"`
- Bugünkü tarih: 7 Nisan 2026 → her iki deadline da geçmiş

**Kök Neden:**
`parse_deadline()` fonksiyonu yalnızca `datetime.strptime()` ile tek format deniyor ve başarısız olursa `None` dönüyordu. Bileşik format (`"tarih1 / tarih2"`) hiçbir `_DATE_FORMATS` kalıbına uymuyordu. Fallback yıl kontrolü ise `2026 < 2026 = False` döndürdüğü için filtreyi geçiyordu.

**Çözüm:**
`parse_deadline()` fonksiyonuna yeni bir katman eklendi: string içindeki tüm tarih adaylarını çıkaran regex ile bileşik deadline'lar da parse edililebilir hale getirildi. Birden fazla tarih bulunduğunda **en geç tarih** döndürülür (en son deadline'ı baz alır).

```python
_MONTH_NAMES = r'(?:January|February|...|December|Jan|...|Dec)'
_DATE_CANDIDATE_RE = re.compile(
    rf'(\d{{1,2}}\s+{_MONTH_NAMES}\s+\d{{4}}|{_MONTH_NAMES}\s+\d{{1,2}}(?:,\s*|\s+)\d{{4}})',
    re.IGNORECASE
)

def parse_deadline(deadline_str: str):
    # 1. Önce tam eşleşme dene (mevcut davranış)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(deadline_str.strip(), fmt)
        except ValueError:
            pass
    # 2. Bileşik string içinden tarih adaylarını çıkar, en geç olanı döndür
    candidates = _DATE_CANDIDATE_RE.findall(deadline_str)
    parsed = []
    for c in candidates:
        for fmt in _DATE_FORMATS:
            try:
                parsed.append(datetime.strptime(c.strip(), fmt))
                break
            except ValueError:
                pass
    return max(parsed) if parsed else None
```

**Davranış Değişikliği:**

| Deadline String | Eski Davranış | Yeni Davranış |
|---|---|---|
| `"15 January 2026 (admission) / 13 February 2026 (scholarship)"` | parse edilemiyor → filtreyi geçiyor | `2026-02-13` → geçmiş → **engelleniyor** |
| `"15 March 2027"` | `2027-03-15` → geçiyor | `2027-03-15` → geçiyor (değişmedi) |
| `"January 15, 2026"` | `2026-01-15` → geçmiş → engelleniyor | değişmedi |

**Tasarım Kararı — Neden En Geç Tarih:**
`"15 January 2026 (admission) / 13 February 2026 (scholarship application)"` gibi bileşik deadline'larda kullanıcı açısından hâlâ başvurulabilir bir pencere varsa göstermek daha doğru. En geç tarih geçmişse tüm pencereler kapanmış demektir.

---

### 3. "Permanent Link to" Prefix Temizliği — `scraper.py` `_extract_listings()`

**Problem:**
Bazı fırsat başlıkları UI'da şu şekilde görünüyordu:
- `"Permanent Link to Padua International Excellence Scholarship Programme"`
- `"Permanent Link to University of the People Online Tuition Free Degrees"`
- `"Permanent Link to Australia Research Training Program (RTP) Scholarships"`

**Kök Neden:**
`_extract_listings()` içinde `<article>` tag'larını tararken anchor elementinin `title` attribute'u tercih ediliyordu. Bazı siteler permalink anchor'larında `title="Permanent Link to [başlık]"` formatı kullanıyor. Bu attribute değeri başlık olarak alınıyordu.

```python
# Eski kod:
try:
    title = a["title"]
except Exception:
    title = a.text.strip()
```

**Çözüm:**
`title` attribute alındıktan hemen sonra `re.sub()` ile prefix temizlendi:

```python
# Yeni kod:
try:
    title = re.sub(r'^permanent\s+link\s+to\s+', '', a["title"], flags=re.IGNORECASE).strip()
except Exception:
    title = a.text.strip()
```

**Etki:**
Tek satırlık düzeltme. Scraping'in geri kalanı (`is_valid_link`, `_is_roundup` kontrolleri) değişmedi — temizlenmiş başlık bu kontrollerden geçiyor.

---

### 4. İkinci Roundup Filtresi Genişletmesi — `scraper.py` `_ROUNDUP_PATTERN`

**Problem:**
Farklı profil testlerinde üç yeni kalıp tespit edildi:

1. **`"Scholarship vs Fellowship: All you need to know"`** → bilgi makalesi, fırsat değil; 2/10 puanla sonuçlarda görünüyordu
2. **`"Professional Fellowships"` / `"Academic Fellowships"`** → AfterSchoolAfrica'nın kategori sayfaları (URL: `/fellowships/professional/`, `/fellowships/academic/`); gerçek fırsat listesi değil
3. **`"Comprehensive List of Government of Canada Undergraduate, Graduate... Scholarships"`** → agregat liste yazısı; `\blist\s+of\s+(scholarship...)\b` mevcut pattern'ı yakalamıyordu çünkü "List of" sonrasında "Government" geliyordu, scholarship keyword'ü değil

**Çözüm:**
`_ROUNDUP_PATTERN` sonuna 3 yeni satır eklendi:

```python
r'|\ball\s+you\s+need\s+to\s+know\b'                             # "Scholarship vs Fellowship: All you need to know"
r'|\bcomprehensive\s+list\b'                                     # "Comprehensive List of Government of Canada..."
r'|^(professional|academic)\s+(fellowships?|scholarships?)\s*$' # Kategori sayfaları: "Professional Fellowships"
```

**Son iki satır için tasarım notları:**
- `comprehensive list` genel tutuldu → "Comprehensive List of X" formatındaki tüm agregat yazıları engellenir
- Kategori pattern'ı (`^...$`) başlangıç-bitiş anchor kullanıyor → "Professional Fellows Program 2026" gibi meşru başlıklar etkilenmiyor; yalnızca tam eşleşme engelleniyor

**Doğrulama Testleri:**
```
"Scholarship vs Fellowship: All you need to know"                → True  ✓
"Comprehensive List of Government of Canada Undergraduate..."    → True  ✓
"Professional Fellowships"                                       → True  ✓
"Academic Fellowships"                                           → True  ✓
"KAUST International Internship 2026"                            → False ✓
"OIST Internship Program in Japan 2026"                          → False ✓
"Padua International Excellence Scholarship Programme"           → False ✓
```

---

## Filtreleme Sistemi — Güncel Durum

### `_ROUNDUP_PATTERN` — Tüm Pattern Kategorileri

```
Kategori                        Örnek Başlık
──────────────────────────────  ──────────────────────────────────────────────
Sayısal liste                   "33 Scholarships Open This Month"
Agregat (for/in)                "Scholarships in Japan", "Grants for Students"
Top/Best listeleri              "Top 75 Fully Funded...", "Best Scholarships..."
How-to yazıları                 "How to Apply for a Scholarship"
Rehber/guide yazıları           "What is a Fellowship?", "Study Abroad Guide"
Rakamla başlayan listeler       "5 Reasons to Apply", "7 Ways to Win"
Essay/personal statement        "How to Write a Scholarship Essay"
Navigation/meta sayfalar        "About", "Contact", "Category", "Author"
Liste veritabanları             "List of Scholarships for...", "Database 2026"
Deadline takip sayfaları        "Scholarship Deadlines Tracker"
Online kurs listeleri           "Harvard Free Online Courses 2026"          ← YENİ
Hazırlık rehberleri             "IELTS Preparation Guide for Beginners"      ← YENİ
Kategori sayfaları              "Professional Fellowships", "Academic..."    ← YENİ
"All you need to know"          "Scholarship vs Fellowship: All you need..." ← YENİ
Kapsamlı liste yazıları         "Comprehensive List of Government of Canada" ← YENİ
```

### `parse_deadline()` — Desteklenen Format Kategorileri

```
Format                                              Örnek
──────────────────────────────────────────────────  ──────────────────────────────
Standart tek tarih                                  "15 March 2026"
Standart tek tarih (virgüllü)                       "March 15, 2026"
Kısaltılmış ay                                      "15 Mar 2026"
Bileşik deadline (yeni)                             "15 Jan 2026 (admission) / 13 Feb 2026 (scholarship)"
Bileşik deadline çok aşamalı (yeni)                 "6 Apr 2026 (STEM); 15 Apr 2026 (International)"
```

---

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

### Bilinen Kısıtlar (Bug Değil)
- Quick Search geniş alanlarda (CS, Engineering) 100+ saniye sürebilir — `scrape_detail` döngüsü sıralı
- Full Scan profil bağımsız scrape yaptığı için kişiselleştirme zayıf; ana sayfada ne varsa onu getirir. OpportunityDesk ana sayfası her taramada aynı Africa-only/postdoc sayfalarını döndürebilir — bunlar Low Match (2/10) olarak doğru skorlanır
- Skorlar çoğunlukla 6'da takılıyor — eligibility cap kuralı sık tetikleniyor (intentional design)
- Quick Search, sitelerin kendi search indexine bağımlı: Claude doğru query üretse bile site ilgili sayfayı o query'e match etmeyebilir (coverage gap)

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
