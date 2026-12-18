# Tespit metrikleri

> `make eval` ile üretilir. Veri **sentetiktir**; sayılar gerçek tesis performansı değildir.

**Tanımlar.** *Yakalanan*: alarm, arıza sürerken ve arızanın yakınını (kendisi ya da onu ölçen denge bölgesi)
göstererek çalmış. *Doğru teşhis*: ayrıca arıza tipi ve konumu da tam doğru (IsolationForest tip üretmez, bu sütun onda
yapısal olarak 0'dır). *Yanlış alarm*: zamanı veya yeri hiçbir arızayla eşleşmeyen olay. Precision/recall saat bazındadır.
Ayar: pencere 7 sa, k = 3,5, en az 4 ardışık saat.

## 1. Ayrılmış veri: 10 farklı gürültü gerçekleşmesi (seed 101–110)

Ana sonuç budur. Ayarlar 1–5 numaralı seed'lerle seçildi, bu seed'ler seçimde kullanılmadı. Arıza takvimi aynı, gürültü farklıdır.

| Yöntem | Precision | Recall | F1 | Yakalanan olay | Doğru teşhis | Yanlış alarm/gün |
|---|---|---|---|---|---|---|
| Kütle dengesi | 0,87 | 0,57 | 0,68 | 78/80 | 70/80 | 0,01 |
| IsolationForest | 0,63 | 0,19 | 0,29 | 54/80 | 0/80 | 0,29 |

### Arıza tipine göre

| Yöntem | Tip | Yakalanan | Doğru teşhis | Medyan gecikme (sa) |
|---|---|---|---|---|
| Kütle dengesi | Kaçak (leak) | 30/30 | 30/30 | 8 |
| Kütle dengesi | Ani tüketim (spike) | 30/30 | 30/30 | 0 |
| Kütle dengesi | Sayaç kayması (drift) | 18/20 | 10/20 | 110 |
| IsolationForest | Kaçak (leak) | 19/30 | 0/30 | 5 |
| IsolationForest | Ani tüketim (spike) | 20/30 | 0/30 | 0 |
| IsolationForest | Sayaç kayması (drift) | 15/20 | 0/20 | 119 |

### Eşikten bağımsız sıralama kalitesi

Saatlerin %44'i anormal olduğundan rastgele bir skorun average precision değeri ≈ 0,44 olur.

| Yöntem | Average precision | ROC AUC |
|---|---|---|
| Kütle dengesi | 0,84 | 0,83 |
| IsolationForest | 0,58 | 0,68 |

## 2. Demo verisi (seed 42, arayüzde görülen)

| Yöntem | Precision | Recall | F1 | Yakalanan olay | Doğru teşhis | Yanlış alarm/gün |
|---|---|---|---|---|---|---|
| Kütle dengesi | 0,88 | 0,51 | 0,64 | 8/8 | 7/8 | 0,07 |
| IsolationForest | 0,74 | 0,25 | 0,37 | 6/8 | 0/8 | 0,27 |

### Arıza bazında (kütle dengesi)

| Arıza | Tip | Konum | Yakalandı | Doğru teşhis | Gecikme (sa) |
|---|---|---|---|---|---|
| A1 | leak | DISTRIBUTION | evet | evet | 7 |
| A2 | leak | SUPPLY | evet | evet | 6 |
| A3 | spike | DYEING | evet | evet | 0 |
| A4 | drift | WASHING | evet | evet | 132 |
| A5 | drift | DISCHARGE | evet | **hayır** | 132 |
| A6 | spike | COOLING_TOWER | evet | evet | 0 |
| A7 | leak | WASHING | evet | evet | 6 |
| A8 | spike | BOILER | evet | evet | 0 |

### Kütle dengesinin ürettiği olaylar

| Teşhis | Konum | Başlangıç | Bitiş | Alarm | Hacim (m³) | Karışabileceği sayaç |
|---|---|---|---|---|---|---|
| leak | DISTRIBUTION | 04.11 12:00 | 06.11 00:00 | 04.11 15:00 | 144 |  |
| leak | SUPPLY | 09.11 17:00 | 10.11 05:00 | 09.11 20:00 | 47 | M01/M02 |
| leak | SUPPLY | 10.11 19:00 | 11.11 02:00 | 10.11 22:00 | 22 | M01/M02 |
| excess_use | DYEING (M04) | 12.11 22:00 | 13.11 00:00 | 12.11 22:00 | 44 |  |
| excess_use | BOILER (M07) | 18.11 14:00 | 18.11 18:00 | 18.11 17:00 | 1 |  |
| meter_drift | WASHING (M05) | 19.11 09:00 | 21.11 16:00 | 19.11 12:00 | 0 |  |
| leak | TREATMENT | 20.11 09:00 | 20.11 14:00 | 20.11 12:00 | 19 | M09 |
| meter_drift | DYEING (M04) | 21.11 16:00 | 21.11 20:00 | 21.11 19:00 | 0 | gerçek tüketim düşüşü |
| excess_use | COOLING_TOWER (M06) | 23.11 09:00 | 23.11 10:00 | 23.11 09:00 | 17 |  |
| leak | WASHING | 25.11 06:00 | 27.11 11:00 | 25.11 09:00 | 232 |  |
| excess_use | BOILER (M07) | 29.11 13:00 | 29.11 14:00 | 29.11 13:00 | 12 |  |

Kaçak hacmi: gerçek 588 m³, tahmin 464 m³.

## 3. Duyarlılık (ayrılmış seed'ler)

### Kütle dengesi eşiği `slow_k`

| Yöntem | Precision | Recall | F1 | Yakalanan olay | Doğru teşhis | Yanlış alarm/gün | Arızasız veride alarm/gün |
|---|---|---|---|---|---|---|---|
| k = 3,0 | 0,85 | 0,65 | 0,73 | 77/80 | 70/80 | 0,07 | 0,08 |
| k = 3,5 | 0,87 | 0,57 | 0,68 | 78/80 | 70/80 | 0,01 | 0,02 |
| k = 4,0 | 0,85 | 0,48 | 0,61 | 70/80 | 67/80 | 0,02 | 0,00 |
| k = 5,0 | 0,87 | 0,28 | 0,41 | 50/80 | 49/80 | 0,02 | 0,00 |

### IsolationForest `contamination`

| Yöntem | Precision | Recall | F1 | Yakalanan olay | Doğru teşhis | Yanlış alarm/gün |
|---|---|---|---|---|---|---|
| c = 0,05 | 0,56 | 0,08 | 0,14 | 40/80 | 0/80 | 0,22 |
| c = 0,10 | 0,63 | 0,19 | 0,29 | 54/80 | 0/80 | 0,29 |
| c = 0,20 | 0,68 | 0,42 | 0,52 | 68/80 | 0/80 | 0,44 |
| c = 0,40 | 0,57 | 0,77 | 0,66 | 59/80 | 0/80 | 0,45 |
