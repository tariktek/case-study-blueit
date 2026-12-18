# Agent değerlendirmesi

> `make agent-eval` ile üretilir. Model: `claude-opus-5-5`. Veri sentetiktir. LLM çıktısı koşudan koşuya değişebilir.

**Sonuç: 6/6** (doğru araç ve beklenen içerik birlikte)

| # | Soru | Çağrılan araçlar | Doğru araç | Beklenen içerik | Araçlarda bulunmayan sayı |
|---|---|---|---|---|---|
| 1 | Bu hafta en çok su nerede kaybedildi? | detect_anomalies, mass_balance, get_facility_graph | evet | evet | yok |
| 2 | 12 Kasım gecesi boyahanede ne oldu? | detect_anomalies, mass_balance, get_facility_graph | evet | evet | yok |
| 3 | Soğutma kulesindeki kayıp normal mi? | mass_balance, mass_balance, detect_anomalies | evet | evet | yok |
| 4 | M05 sayacına güvenebilir miyiz? | get_timeseries, detect_anomalies, get_facility_graph, mass_balance, mass_balance, get_timeseries, mass_balance | evet | evet | yok |
| 5 | Son 30 günde toplam kaç m³ su kaçakla kayboldu? | detect_anomalies, mass_balance | evet | evet | yok |
| 6 | Deşarj limitlerimiz neler? | get_discharge_limits | evet | evet | yok |

## Yanıtlar

### 1. Bu hafta en çok su nerede kaybedildi?

Bu hafta en çok su **Yıkama / durulama (M05)** ünitesinde kaybedildi: 25 Kasım 06:00 ile 27 Kasım 11:00 arasında **232,4 m³** kaçak var.

**Neye dayanıyor**
- **Arıza taraması:** Haftanın tek kaçağı bu. Şiddeti 6,2, yani gürültü sayılmaz. Araç sayaç hatası ihtimali de göstermiyor. Hacim yalnız alarm eşiğinin aşıldığı saatleri kapsıyor, gerçek kayıp daha yüksek olabilir.
- **Su dengesi:** Tesis genelinde açıklanamayan su 267,0 m³, girişin %3,2'si. Fark proses üniteleri ve drenaj bölümünde toplanıyor (267,3 m³). Bu da kaçağın yeriyle uyumlu. Bu rakam ölçüm gürültüsünü de içerir, kaçağa ek bir kayıp olarak okunmamalı.

**Ayrıca:** Buhar kazanı (M07) 29 Kasım 13:00–14:00 arasında 11,8 m³ fazla su çekti. Bu kaçak değil, aşırı tüketim: su drenaja gitti. Kısa sürdü ama şiddeti çok yüksek (104,5), yani gerçek bir olay.

Kaçak alarmı 27 Kasım'da bitmiş, ancak veri nedenini ve onarım yapılıp yapılmadığını göstermiyor.

Öneri: Yıkama / durulama ünitesinin (M05) su giriş hattını, vanalarını ve drenaj bağlantısını sahada sızıntı için kontrol ettirin.

### 2. 12 Kasım gecesi boyahanede ne oldu?

12 Kasım gecesi Boyama ünitesinde (M04) 22:00 ile 00:00 arasında normalin üzerinde, 44,0 m³ fazla su çekildi. Bu bir kaçak değil, aşırı tüketim: su kaybolmadı, drenaja gitti.

- **Arıza taraması:** 20:00-08:00 arasında tek olay bu. Kaçak hacmi 0,0 m³, sayaç hatası olasılığı da işaretlenmedi. Olayın şiddet değeri 17,5; yani kısa sürse de gürültü değil, gerçek.
- **Su dengesi:** Boyama gece boyunca 283,9 m³ su çekti, üretime göre beklenen 244,9 m³ idi. Gecenin toplam sapması 39,0 m³ (yüzde 15,9). Bu değer bütün geceyi kapsadığı için yalnızca alarm saatlerini sayan 44,0 m³'ten farklı.

Fazla suyun nedenini veri göstermiyor. Açık kalan bir vana, fazladan durulama veya tekrarlanan bir parti olabilir; bunlar yalnızca olasılık.

Öneri: 12 Kasım 22:00-00:00 arasındaki boyama parti kayıtlarını vardiya sorumlusuyla inceleyin ve o saatlerde çalışan makinelerin su giriş ve boşaltma vanalarını kontrol edin.

### 3. Soğutma kulesindeki kayıp normal mi?

Evet, soğutma kulesindeki kayıp kasım genelinde normal. Tek istisna, 23 Kasım 09:00-10:00 arasında fazladan çekilen 17,1 m³ su.

**Kasım geneli (su dengesi aracı)**
- Kule sayacı (M06) 4.605,7 m³ ölçtü, üretime göre beklenen 4.593,0 m³. Sapma yalnız %0,3.
- Bu suyun %75,0'inin, yani 3.454,2 m³'ün kaybolması beklenir. Soğutma kulesi suyu buharlaştırarak çalıştığı için bu kaçak sayılmaz.
- Son 7 günde de durum aynı: sapma %0,5.

**23 Kasım olayı (arıza tespit aracı)**
- Bu olay kaçak değil, aşırı tüketim olarak teşhis edildi: fazla su drenaja gitti.
- Kısa sürdü ama sinyali çok güçlü (şiddet 23,2), yani gürültü değil. Nedenini veri göstermiyor. Blöf veya şamandıra vanasının açık kalması olası.
- Ay boyunca kulede başka olay görünmüyor.

**Belirsizlik:** Kulede blöf sayacı yok. Beklenen kayıp ölçüm değil, varsayılan katsayıyla yapılan bir hesap.

Öneri: Kulenin blöf ve şamandıra vanalarının tam kapandığını sahada kontrol ettirin.

### 4. M05 sayacına güvenebilir miyiz?

Yıkama / durulama sayacına (M05) kasımın geneli için güvenebilirsiniz, ama 15-21 Kasım haftasının değerlerine güvenmeyin. Sayaç o hafta düşük ölçtü. Sapma 19 Kasım 09:00 ile 21 Kasım 16:00 arasında alarm verecek düzeye çıktı ve bu saatlerde beklenenin %9,1 altında okudu.

**Neye dayanıyor**
- **Haftalık sapma:** Sayaç özetine göre M05, üretime göre beklenenden ilk iki hafta yalnızca %0,8 ve %0,2 saptı. 15-21 Kasım'da ise %6,4 düşük okudu.
- **Su dengesi:** Aynı hafta dağıtım hattında 224,1 m³ açıklanamayan fark var. Proses ünitelerinin çıkışında ise beklenenden 237,8 m³ fazla su görünüyor. Su drenaja ulaştığı için bu, kaçağa değil M05'in eksik ölçmesine işaret ediyor.
- **Sonrası:** 28-30 Kasım'da sapma %1,4'e indi. 22-30 Kasım'da dağıtım hattındaki fark da yalnızca -22,7 m³. Sayaç şu an normal görünüyor, ama düzelmenin nedenini veri göstermiyor.

**Karıştırılmaması gerekenler**
- **22-28 Kasım'daki %9,0 fazlalık:** Bu, sayaç hatası gibi görünmüyor. Arıza taraması, 25 Kasım 06:00 ile 27 Kasım 11:00 arasında yıkamada 232,4 m³'lük bir kaçak buldu.
- **Aylık toplam:** Sapmanın ay genelinde yalnızca %0,8 olması yanıltıcı olabilir, çünkü düşük okunan hafta ile kaçaklı hafta birbirini dengeliyor.

Öneri: M05'i taşınabilir bir debimetreyle yerinde karşılaştırın ve gerekirse kalibre ettirin.

### 5. Son 30 günde toplam kaç m³ su kaçakla kayboldu?

Son 30 günde (1-30 Kasım) kaçak olarak tespit edilen toplam kayıp **464,1 m³**. Bunun 88,2 m³'ü gerçek kaçak değil, sayaç hatası olabilir.

| Konum | Ne zaman | Kayıp (m³) | Not |
|---|---|---|---|
| Yıkama / durulama | 25 Kasım 06:00 – 27 Kasım 11:00 | 232,4 | En büyük kaçak |
| Yumuşak su dağıtım hattı | 4 Kasım 12:00 – 6 Kasım 00:00 | 143,5 | |
| Ham su hattı ve yumuşatma | 9 Kasım 17:00 – 11 Kasım 02:00, iki olay | 69,4 | Sayaç hatası da olabilir (M01/M02) |
| Atık su arıtma | 20 Kasım 09:00 – 14:00 | 18,9 | Sayaç hatası da olabilir (M09) |

**Dayanak:** Rakamlar arıza tespit aracının kütle dengesi sonucudur. Yalnız alarm eşiğinin aşıldığı saatleri kapsar, bu yüzden gerçek kayıp daha yüksek olabilir.

Tüm tesisin su dengesinde açıklanamayan hacim 768,2 m³, yani girişin yüzde 2,2'si. Bu rakam ölçüm gürültüsünü ve sayaç sapmasını da içerdiği için tamamı kaçak sayılmaz.

Ayrıca 73,9 m³ aşırı tüketim var. Bu su kaçakla kaybolmadı, drenaja gitti; toplama dahil değil.

Öneri: Yıkama / durulama ünitesinde boru, vana ve bağlantıları sahada kontrol ettirip 25-27 Kasım kaçağının kaynağının onarıldığını doğrulayın.

### 6. Deşarj limitlerimiz neler?

Atık suyunuzu alıcı ortama (dere, göl, deniz) doğrudan veriyorsanız KOİ en fazla 300 mg/L, pH 6 ile 9 arası, renk en fazla 280 Pt-Co olmalı. Tüm limitler, 2 saatlik kompozit numune için:

| Parametre | Limit |
|---|---|
| Kimyasal oksijen ihtiyacı (KOİ) | 300 mg/L |
| Askıda katı madde (AKM) | 140 mg/L |
| Amonyum azotu (NH4-N) | 5 mg/L |
| Serbest klor | 0,3 mg/L |
| Toplam krom | 2 mg/L |
| Sülfür (S-2) | 0,1 mg/L |
| Sülfit | 1 mg/L |
| Fenol | 1 mg/L |
| Balık biyodeneyi (ZSF) | 4 |
| pH | 6–9 |
| Renk | 280 Pt-Co |

**Dayanak:** Deşarj limitleri aracına göre kaynak, Su Kirliliği Kontrolü Yönetmeliği, Tablo 10.2: Tekstil Sanayii (Dokunmuş Kumaş Terbiyesi ve Benzerleri). [Yönetmelik eki](https://www.mevzuat.gov.tr/MevzuatMetin/yonetmelik/7.5.7221-EK.docx), erişim tarihi 18.12.2026.

**Dikkat edilecek iki nokta:**
- Kanalizasyona deşarj ediyorsanız bu tablo değil, kanalizasyon idaresinin kendi limitleri geçerlidir.
- Tesiste su kalitesi ölçümü yok. Bu yüzden limitlere uyup uymadığınızı bu veri göstermiyor.

Öneri: Deşarj noktasından 2 saatlik kompozit numune aldırıp tablodaki parametreleri laboratuvarda ölçtürün.
