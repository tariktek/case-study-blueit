# AquaTwin Agent

Bir tekstil boyahanesinin su akışını modelleyen, sayaç verisindeki kaçak ve arızaları bulan ve "Nerede, ne zaman, neden su kaybediyoruz?" sorusunu Türkçe yanıtlayan küçük bir dijital ikiz ve yapay zekâ asistanı.

> **Tüm sayaç verisi sentetiktir.** Sonuçlar yöntemin davranışını gösterir, gerçek bir tesisin performansını değil.

**▶ [Demo videosu (1,5 dakika, sessiz)](docs/demo.mp4)**

[![AquaTwin arayüzü](docs/images/app.png)](docs/demo.mp4)

## Problem

Boyahane suyu çok tüketir ve bu su birçok noktaya dağılır. Fatura yalnızca toplamı gösterir: saatte 4 m³'lük gizli bir kaçak, saatte 60 m³ çeken bir tesiste üretim dalgalanması gibi görünür. Üstelik "eksik su" her zaman kaçak değildir. Açık kalmış bir vana veya yanlış ölçen bir sayaç da aynı şüpheyi uyandırır ama sahada farklı iş gerektirir. AquaTwin bu üç durumu ayırmaya çalışır.

## Mimari

```mermaid
flowchart LR
    S["Sayaçlar M01–M09<br/>(sentetik, saatlik)"] --> B["Kütle dengesi<br/>giren − çıkan − beklenen kayıp"]
    S --> D["Üretime göre<br/>beklenen tüketim"]
    B --> T["Teşhis kuralları"]
    D --> T
    T --> A["6 araç<br/>tools.py"]
    Y["Yönetmelik limitleri"] --> A
    A <--> L["Claude<br/>(abonelik veya API)"]
    A --> U["Streamlit arayüzü<br/>+ three.js 3B tesis"]
    L --> U
```

Teşhis, hangi dengenin hangi yönde bozulduğuna bakar:

| Gözlem | Teşhis |
|---|---|
| Tek bir bölgede su eksiliyor | Kaçak (`leak`) |
| Komşu iki bölge zıt yönde bozuluyor | Aradaki ortak sayaç yanlış ölçüyor (`meter_drift`) |
| Ünite üretimin gerektirdiğinden fazla çekiyor, dengeler kapalı | Su drenaja gidiyor, ör. açık vana (`excess_use`) |

## Çalıştırma

Python 3.11+ ve `make` gerekir.

```bash
make setup
make data
make app
```

3B tesis görünümünde ▶ ile ay boyunca ilerleyebilir, "Sonraki olay" ile alarmlara atlayabilir, bir üniteye tıklayıp sayacının grafiğini açabilirsiniz. Modeller temsilîdir, ölçekli değildir. 3B görünüm WebGL yoksa kendiliğinden daha sade bir çizime geçer, internet bağlantısı istemez.

Grafikler tek başına çalışır. Sohbet için iki seçenek var:

| `AGENT_BACKEND` | Ne gerekir |
|---|---|
| `subscription` (varsayılan) | Makinede [Claude Code](https://code.claude.com/docs) kurulu ve `claude` ile giriş yapılmış olması. API anahtarı gerekmez, kullanım aboneliğin limitinden düşer. |
| `api` | `.env` dosyasında `ANTHROPIC_API_KEY` |

Değiştirmek için `.env.example` dosyasını `.env` adıyla kopyalayın. Abonelik modu kişinin kendi makinesindeki demo içindir. Başkalarına sunulan bir üründe [Anthropic'in koşulları](https://code.claude.com/docs/en/legal-and-compliance) gereği `api` kullanılmalıdır.

| Komut | Ne yapar |
|---|---|
| `make eval` | Tespit metriklerini ve grafikleri üretir → [reports/metrics.md](reports/metrics.md) |
| `make agent-eval` | 6 soruyu canlı agent'a sorar → [reports/agent_eval.md](reports/agent_eval.md) (Claude bağlantısı gerekir) |
| `make test` | Testleri çalıştırır |

## Sonuçlar

10 farklı gürültü gerçekleşmesi × 8 arıza = 80 olay. Ayarlar başka seed'lerle (1–5) seçildi.

| Yöntem | Yakalanan olay | Doğru teşhis | Yanlış alarm/gün | Saatlik F1 |
|---|---|---|---|---|
| Kütle dengesi | 78/80 | 70/80 | 0,01 | 0,68 |
| IsolationForest | 54/80 | tip üretmez | 0,29 | 0,29 |

Kütle dengesinin arıza tipine göre kırılımı:

| Tip | Yakalanan | Doğru teşhis | Medyan gecikme |
|---|---|---|---|
| Kaçak | 30/30 | 30/30 | 8 saat |
| Ani tüketim | 30/30 | 30/30 | 0 saat |
| Sayaç kayması | 18/20 | 10/20 | 110 saat |

- **Saatlik recall düşüktür (0,57).** Kayma günlerce eşiğin altında büyür ve bu saatler "kaçırıldı" sayılır.
- **Hacim düşük tahmin edilir.** Demo verisinde gerçek kaçak 588 m³, tahmin 464 m³'tür. Alarm öncesi saatler hesaba girmez.
- **IsolationForest karşılaştırması ona elverişsizdir.** Yöntem arızaları nadir varsayar, burada saatlerin %44'ü arızalıdır. Eşikten bağımsız ölçüde de geridedir (average precision 0,58'e karşı 0,84).

**Asistan:** 6 soruluk değerlendirmede son üç koşu 5/6, 6/6 ve 6/6 verdi (doğru araç ve beklenen içerik birlikte, model Claude Opus 5.5). Yanıtların tamamı [reports/agent_eval.md](reports/agent_eval.md) dosyasındadır. 6 soru küçük bir kümedir ve içerik kontrolü anahtar kelimeye dayanır. İlk koşu 4/6 çıkmış, ardından kelime listesi düzeltilmiştir ([ayrıntı](docs/karar_notlari.md)).

## Neyi kaçırıyor ve neden

![M09 kayması kaçak sanılıyor](docs/images/m09_drift.png)

Grafikte arıtma çıkışında kaçak alarmı var, oysa gerçek arıza deşarj sayacının (M09) yavaşça eksik ölçmesi. M09 hattın son sayacıdır. Arkasında onu doğrulayacak ikinci bir denge yoktur, bu yüzden "su kayboldu" ile "sayaç az gösterdi" aynı izi bırakır. Aynı durum giriş sayaçları M01 ve M02 için de geçerlidir.

Bu bir eşik sorunu değil, **ölçüm noktası eksikliğidir**. Sistem bu alarmlara "M09 olabilir" notunu ekler ve agent saha kontrolü önerir. Kalıcı çözüm, çıkışa ikinci bir sayaç veya periyodik taşınabilir debimetre ölçümüdür.

İkinci zayıflık çakışan kaymalardır: M05 ve M09 aynı anda eksik ölçtüğünde iz, aradaki M08 arızasına benzer.

## Tasarım kararları

- **Neden kütle dengesi?** Eğitim verisi gerektirmez ve alarmın nedeni tek cümleyle açıklanır. Tesis ekibi "model böyle dedi" alarmına değil, "bu iki sayaç arasında saatte 4 m³ eksik" alarmına gider.
- **Neden LLM hesap yapmıyor?** Yanıttaki her sayı bir araç çıktısından gelir. `make agent-eval`, yanıttaki sayıları araç çıktılarında arar ve bulunmayanları raporlar.
- **Etiketler tespitten yalıtıldı.** Arıza listesini yalnız simülatör ve değerlendirme okur, bunu bir test denetler.
- **Deşarj limitleri resmî ekten alındı.** [Su Kirliliği Kontrolü Yönetmeliği](https://www.mevzuat.gov.tr/MevzuatMetin/yonetmelik/7.5.7221-EK.docx) Tablo 10'un güncel hali 2004 tarihli ilk metinden farklıdır: Tablo 10.2'de KOİ 400'den 300 mg/L'ye inmiş, renk parametresi eklenmiştir.

Elenen alternatifler ve gerekçeleri: [docs/karar_notlari.md](docs/karar_notlari.md)

## Gerçek tesise geçişte gerekenler

- **Tank seviyeleri.** Dengeleme havuzu ve depolar suyu saatlerce tutar. Seviye sensörü yoksa denge saatlik değil günlük kapatılmalıdır. Simülasyonda depolama yoktur, gerçek hayattaki en büyük fark budur.
- **Kayıp katsayıları.** Buharlaşma (%75) ve buhar kaybı (%30) varsayımdır, tesiste kalibre edilmelidir. Simülatör ve denge hesabı aynı katsayıları kullandığı için buradaki sonuçlar iyimserdir.
- **Veri kalitesi.** Sayaç sıfırlama, birim karışıklığı, saat kayması ve uzun kesintiler ele alınmadı. Yalnız rastgele tekil boşluklar simüle edildi.
- **Canlı çalışma.** Eşikler şu an ayın tamamından hesaplanıyor. Canlıda yalnız geçmiş veriyle hesaplanmalıdır.

**Mevcut bir platforma entegrasyon:** Araçlar arayüzden ve LLM'den bağımsız Python fonksiyonlarıdır. Aynı katman bir REST API veya MCP sunucusu olarak sunulabilir. Yeni bir tesis için değişmesi gereken yer `config/facility.yaml` (sayaçlar, bölgeler, katsayılar) ve veri okuma fonksiyonudur.

## Sonraki adımlar

- Yönetmelik ve BREF dokümanları üzerinde RAG
- Tüketim tahmini (forecasting)
- BATADAL gibi gerçekçi bir veri setinde doğrulama
- Çoklu tesis için kalıcı bilgi grafı

## Plan ve karar notları

Kapsam ve başarı kriterleri [plan.md](plan.md) dosyasında tanımlandı. Uygulama sırasında alınan kararlar [karar notlarında](docs/karar_notlari.md) kayıtlıdır.
