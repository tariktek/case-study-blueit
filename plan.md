# AquaTwin Agent: Plan

Blueit AI Engineer başvurusu için 2–3 günlük case study.

## 1. Amaç

Bir tekstil boyahanesinin su akışını modelleyen, sayaç verisindeki kaçak ve anomalileri tespit eden ve "nerede, ne zaman, neden su kaybediyoruz?" sorusunu Türkçe yanıtlayan küçük bir **dijital ikiz + AI agent** demosu.

Gösterilmek istenenler:
- Endüstriyel su verisini anlama (akış haritası, kütle dengesi)
- Zaman serisinde anomali tespiti ve **ölçülebilir** değerlendirme
- Tool-calling yapan bir LLM agent'ı doğru kurgulama (hesap araçlarda, yorum LLM'de)
- Fikri kısa sürede çalışan ürüne dönüştürme

## 2. Kapsam

**Kapsam içinde**
- 9 düğümlü tesis grafı (NetworkX)
- 30 günlük, saatlik sentetik sayaç verisi + kontrollü arıza enjeksiyonu
- Kütle dengesi tabanlı tespit + IsolationForest, ikisinin karşılaştırması
- 5 araçlı agent (Claude API tool use)
- Streamlit arayüzü (grafikler + chat)
- README, değerlendirme tablosu, 2 dk demo videosu

**Kapsam dışında (README'de "Sonraki adımlar" olarak yazılacak)**
- Tam RAG (yönetmelik + BREF dokümanları)
- Tahmin (forecasting) modelleri
- Gerçek veri setiyle (ör. BATADAL) doğrulama
- Neo4j / kalıcı knowledge graph
- Çoklu tesis, kullanıcı yönetimi, deployment

**Zaman kalırsa (opsiyonel):** `simulate_recovery` what-if aracı ("yıkama suyunun %30'u geri kazanılırsa").

## 3. Tesis modeli

| Düğüm | Açıklama | Sayaç |
|---|---|---|
| MAINS | Şebeke girişi | M01 |
| WELL | Kuyu girişi | M02 |
| SOFTENING | Yumuşatma ünitesi (çıkış) | M03 |
| DYEING | Boyama makineleri | M04 |
| WASHING | Yıkama / durulama | M05 |
| COOLING_TOWER | Soğutma kulesi | M06 |
| BOILER | Buhar kazanı | M07 |
| WWTP | Atık su arıtma girişi | M08 |
| DISCHARGE | Deşarj (kanal / alıcı ortam) | M09 |

Akış: `MAINS, WELL → SOFTENING → {DYEING, WASHING, COOLING_TOWER, BOILER} → WWTP → DISCHARGE`

Bilinen (beklenen) kayıplar, `config/facility.yaml` içinde katsayı olarak tutulacak:
- Soğutma kulesi buharlaşma + sürüklenme kaybı
- Kazan buhar / blöf kaybı
- Ürünle çıkan nem
- Arıtma çamuru ile çıkan su

Kütle dengesi: `residual(t) = Σ giriş(t) − Σ çıkış(t) − beklenen_kayıp(t)`. Normalde sıfır civarında gürültü, kaçakta kalıcı pozitif sapma.

## 4. Sentetik veri

- 30 gün × 24 saat = 720 zaman adımı, sabit `seed`
- Üretim profili: hafta içi 3 vardiya, cumartesi 2, pazar düşük. Proses tüketimi üretime bağlı.
- Gürültü: sayaç başına %2–3 Gauss gürültü
- Eksik veri: rastgele %1 boşluk (anomali değil, pipeline bunu tolere etmeli)

**Enjekte edilen arızalar** (etiketler `data/anomalies.csv`: `id, type, node, meter, start, end, magnitude`):

| Tip | Davranış | Beklenen zorluk |
|---|---|---|
| `leak` | Bir hatta sayaçsız, sabit ek kayıp (ör. +4 m³/h, günlerce) | Kütle dengesinde kolay, tekil sayaçta zor |
| `spike` | 1–3 saatlik ani yüksek tüketim (vana açık unutuldu) | İki yöntemde de kolay |
| `drift` | Bir sayaç kademeli olarak sapıyor (kalibrasyon kayması) | En zor. Başarısızlık analizi için önemli |

Toplam 6–8 arıza olayı: her tipten en az 2.

## 5. Tespit yöntemleri

1. **Kütle dengesi (baseline, açıklanabilir):** düğüm/alt sistem bazında residual. Rolling medyan + `k × MAD` eşiği. Alarm için en az N ardışık saat koşulu.
2. **IsolationForest:** özellikler = saat, haftanın günü, üretim, sayaç değerleri, residual'lar, rolling istatistikler.
3. (Opsiyonel) İkisinin birleşimi.

**Değerlendirme** (`notebooks/` değil, `src/evaluate.py` ile tekrar üretilebilir):
- Nokta bazlı precision / recall / F1
- Olay bazlı: yakalanan olay oranı, yanlış alarm sayısı/gün
- Tespit gecikmesi (saat)
- Arıza tipine göre kırılım tablosu → `reports/metrics.md`
- En az 1 başarısız örneğin grafikli analizi (muhtemelen `drift`)

## 6. Agent

Model: Claude API, tool use. Model adı `.env` içinden (`ANTHROPIC_MODEL`).

**Temel kural:** LLM hiçbir sayıyı kendisi hesaplamaz. Tüm sayılar araçlardan gelir, LLM yorumlar ve öneri verir.

| Araç | Girdi | Çıktı |
|---|---|---|
| `get_facility_graph` | – | Düğümler, kenarlar, sayaçlar |
| `get_timeseries` | `meter`, `start`, `end`, `agg` | Özet istatistik + seyrekleştirilmiş seri |
| `mass_balance` | `node` veya `subsystem`, `start`, `end` | Residual özeti, tahmini kayıp (m³) |
| `detect_anomalies` | `start`, `end`, `method` | Anomali olay listesi (konum, zaman, şiddet) |
| `get_discharge_limits` | `parameter?` | `config/discharge_limits.json` içeriği |
| `simulate_recovery` *(opsiyonel)* | `source_node`, `ratio` | Tasarruf (m³/ay), yeni toplam çekim |

`discharge_limits.json`: Su Kirliliği Kontrolü Yönetmeliği tekstil sektörü tablosundan **elle doğrulanarak** doldurulacak. Doğrulanamayan değer yazılmaz. Kaynak ve tablo numarası dosyada belirtilir.

**Agent değerlendirmesi** (`tests/agent_eval.yaml`, 6 soru):
1. "Bu hafta en çok su nerede kaybedildi?"
2. "12 Kasım gecesi boyahanede ne oldu?"
3. "Soğutma kulesindeki kayıp normal mi?"
4. "M05 sayacına güvenebilir miyiz?" (drift)
5. "Son 30 günde toplam kaç m³ su kaçakla kayboldu?"
6. "Deşarj limitlerimiz neler?"

Her soru için beklenen araç(lar) ve beklenen konum/zaman. Skor = doğru araç seçimi + doğru konum.

## 7. Arayüz (Streamlit)

- Sol: 3B tesis görünümü (three.js, saat saat oynatılır, borular ve üniteler anomali durumuna göre renkli), seçilen sayacın zaman serisi + anomali bantları, kütle dengesi grafiği
- Sağ: Türkçe chat, agent'ın çağırdığı araçlar açılır panelde görünür (şeffaflık)
- Üst: KPI'lar (toplam çekim, tahmini kayıp m³, aktif alarm sayısı)

## 8. Repo yapısı

```
aquatwin-agent/
├── plan.md
├── README.md
├── pyproject.toml
├── .env.example
├── config/
│   ├── facility.yaml
│   └── discharge_limits.json
├── data/                  # üretilen veri (git'e girmez, script ile üretilir)
├── src/aquatwin/
│   ├── facility.py        # graf + kayıp katsayıları
│   ├── simulate.py        # sentetik veri + arıza enjeksiyonu
│   ├── balance.py         # kütle dengesi
│   ├── detect.py          # MAD eşiği + IsolationForest
│   ├── evaluate.py        # metrikler → reports/metrics.md
│   ├── plant_view.py      # 3B görünümün verisi
│   ├── tools.py           # agent araçları (saf Python fonksiyonları)
│   └── agent.py           # Claude tool-use döngüsü
├── app/
│   ├── streamlit_app.py
│   ├── plant3d/           # three.js tesis görünümü
│   └── static/            # yazı tipi
├── reports/
│   ├── metrics.md
│   └── figures/
└── tests/
    ├── test_simulate.py
    ├── test_balance.py
    ├── test_tools.py
    └── agent_eval.yaml
```

## 9. Gün gün plan

### 1. gün: Veri ve tespit
- [x] Repo iskeleti, `pyproject.toml`, `.env.example`
- [x] `facility.yaml` + `facility.py` (graf, kayıp katsayıları)
- [x] `simulate.py`: üretim profili, akışlar, gürültü, eksik veri, arıza enjeksiyonu, `anomalies.csv`
- [x] Görsel kontrol: her sayaç ve residual grafiği
- [x] `balance.py` + `detect.py` (MAD + IsolationForest)
- [x] `evaluate.py` → `reports/metrics.md`
- [x] Testler: kütle korunumu (arızasız veride residual ≈ 0), seed tekrarlanabilirliği

### 2. gün: Agent
- [x] `tools.py`: araçlar, JSON-serileştirilebilir çıktılar, kısa ve özet dönüşler
- [x] `discharge_limits.json` (doğrulanmış değerlerle)
- [x] `agent.py`: sistem promptu (Türkçe, sayı uydurma yasağı), tool-use döngüsü, maksimum adım limiti
- [x] `agent_eval.yaml` ile 6 soruyu koş, sonuçları `reports/agent_eval.md`'ye yaz
- [x] Başarısız soruları analiz et, araç açıklamalarını iyileştir

### 3. gün: Arayüz ve sunum
- [x] Streamlit arayüzü
- [x] (Opsiyonel) `simulate_recovery`
- [x] README: problem, mimari diyagram, nasıl çalıştırılır, sonuçlar, sınırlamalar, sonraki adımlar, Blueit'e entegrasyon notu, AI kullanım notu
- [x] 2 dk demo videosu
- [x] Temiz kurulumdan baştan çalıştırma testi

## 10. README taslağı

1. Problem (1 paragraf, tesis bakışıyla)
2. Demo (gif / video linki)
3. Mimari (diyagram)
4. Nasıl çalıştırılır (3 komut)
5. Sonuçlar: metrik tablosu + agent eval tablosu
6. Neyi kaçırıyor ve neden (başarısızlık analizi)
7. Tasarım kararları (neden kütle dengesi, neden LLM hesap yapmıyor, vb.)
8. Gerçek tesise geçişte gerekenler (sensör, veri kalitesi, kalibrasyon)
9. Sonraki adımlar (RAG, forecasting, BATADAL doğrulaması, knowledge graph)

## 11. Başarı kriterleri

- `make data && make eval && make app` ile temiz kurulumda çalışıyor
- Leak ve spike olaylarının tamamına yakını yakalanıyor, drift'in sınırları dürüstçe belgelenmiş
- Agent 6 sorunun en az 5'inde doğru aracı seçip doğru konumu buluyor
- Her tasarım kararını mülakatta 1–2 cümleyle savunabiliyorum
