# Karar notları

Her adımda ne yapıldığı, hangi alternatiflerin elendiği ve nedeni. Sayılar geliştirme seed'lerinden (1–5) gelir, aksi belirtilmedikçe.

## 1. Tesis modeli ve sentetik veri

- **Denge dört bölgede kapatılıyor** (besleme, dağıtım, proses, arıtma). Kaçak yalnız iki sayaç grubu arasında konumlanabilir. Ünite düzeyine inmek için üretime göre beklenen tüketim kullanılıyor.
- **Ani tüketim (spike) suyu drenaja gidiyor**, kaybolmuyor. Açık kalan vana fiziksel olarak böyle davranır. Sonuç: kütle dengesi tek başına bunu göremez, ikinci bir sinyal (üretime göre beklenen tüketim) gerekti.
- **Arızalar ayın %44'ünü kaplıyor.** 8 olayı 30 güne sığdırmanın bedeli bu. IsolationForest'ın "anomali nadirdir" varsayımını bozar ve raporda belirtilir.
- **Gerçek kayıplar katsayıların etrafında dalgalanıyor** (%8, gün içi salınım). Yoksa denge, gerçekte olmayacak kadar temiz kapanırdı.

## 2. Tespit

- **Rolling medyan yumuşatma için, referans için değil.** Residual'ı kendi medyanıyla karşılaştırmak günler süren kaçağı "yeni normal" yapardı. Pencere geriye dönük: ortalanmış pencere geleceği görür ve gecikmeyi olduğundan iyi gösterir.
- **Eşik, m³/h yerine debinin yüzdesi üzerinden.** Sayaç hatası debiyle büyür. Mutlak eşikte sakin pazar günleri MAD'ı küçültüyor, sıradan hafta içi gürültüsü alarm veriyordu. Değişiklik arızasız veride yanlış alarmı günde yaklaşık 0,3'ten 0,02'ye indirdi (k = 4).
- **k = 3,5:** arızasız veride ayda en fazla 2 yanlış alarm veren en küçük değer. Ölçüt önce kondu, değer sonra seçildi.
- **Eksik saatler doldurulmuyor.** İlk sürüm 3 saate kadar interpolasyon yapıyordu. Vardiya geçişine denk gelen tek bir boşluk 25 m³/h'lik sahte sıçrama üretti. Medyan boşluklara zaten dayanıklı, hacimler ölçülen saatlerin ortalamasıyla hesaplanıyor.
- **Sayaç arızası için ayrıca 48 saatlik pencere.** Kayma yavaştır. 24 saat 7/10, 48 ve 72 saat 9/10 kayma yakaladı. En kısa yeterli değer seçildi.

**Denenip reddedilen:** Sayaç arızası için iki dengenin ayrı ayrı k yerine k/√2'yi geçmesi. İstatistiksel olarak makul görünüyordu ama M05 ve M09 aynı anda kaydığında suçu sürekli M08'e attı ve bir seed'de gerçek kaçağı gizledi.

## 3. Değerlendirme

- **Demo verisi tek başına kanıt değil.** 8 olayla şans payı yüksek, bu yüzden ana tablo 10 ayrı seed'den geliyor. Arıza takvimi aynı, yani sonuç "farklı arızalar"a değil "farklı gürültü"ye genellenir.
- **Yakalama için konum koşulu.** İlk metrik yalnız zaman çakışmasına bakıyordu. Bir hafta süren kaymanın içine düşen her rastgele alarm "yakalandı" sayılıyordu. Düzeltince IsolationForest 70/80'den 52/80'e, kütle dengesi 80/80'den 77/80'e düştü. Sonraki tespit düzeltmelerinden sonraki nihai değerler: 54/80 ve 78/80.
- **Gecikme alarm anından ölçülüyor**, olayın geriye dönük başlangıcından değil. 4 ardışık saat koşulu gecikmeye dahildir.

## 4. Agent

- **Elle yazılmış tool-use döngüsü.** SDK'nın hazır tool runner'ı da iş görürdü. Adım sınırı, sınırda cevaba zorlama ve araç çağrılarını arayüzde gösterme için kontrol gerekti.
- **Toplamlar araçtan hazır geliyor** (`total_leak_m3`, `leak_by_location_m3`), böylece modelin toplama yapması gerekmiyor.
- **Belirsizlik veride taşınıyor.** `could_also_be` alanı olmadan modelin M09 belirsizliğini bilmesinin yolu yoktu.
- **Haftalık sapma alanı.** Yavaş kayma alarm üretmeyebilir. "Alarm yok, sayaca güvenin" demek yanlış güvence olurdu. Demo verisinde M05 o hafta −%6,4, diğer üniteler en fazla ±%0,5.
- **Araçlar LLM olmadan test ediliyor.** Her soru için doğru cevabı içermesi gereken referans çağrı var. Canlı koşuda yanlış cevap çıkarsa sorun araçta mı modelde mi ayırt edilebilir.

- **Varsayılan backend abonelik.** `claude -p`, makinedeki Claude Code girişiyle çalışır. Araçlar bu süreçte kalır ve CLI'a localhost'ta küçük bir MCP sunucusuyla açılır, böylece aynı Python fonksiyonları iki backend'de de kullanılır. Claude Agent SDK da iş görürdü ama yeni bağımlılık demekti.
- **CLI kısıtlı çalışır:** kabuk, dosya ve web araçları kapalı, kullanıcı ayarları ve diğer MCP sunucuları yüklenmez. MCP sunucusu rastgele bir port ve tek kullanımlık anahtar ister. API anahtarları alt sürece verilmez, yoksa CLI sessizce ücretli API'ye geçebilirdi.
- **Adım sınırı burada çağrı bütçesi.** CLI tur sayısını dışarı vermez. 6 tur yerine 12 çağrı sayılır, sonrasında araçlar "eldekiyle yanıtla" hatası döner.
- **Değerlendirme ölçütü ilk koşudan sonra düzeltildi.** İlk koşu 4/6 çıktı. 3 ve 4. yanıtlar doğruydu ama anahtar kelimeler ek farkına takılmıştı ("buharlaştırarak", "kalibre"). Kelimeler köke indirildi, 4. soruya tarih koşulu eklendi. Sonraki üç koşu 5/6, 6/6, 6/6. Anahtar kelime kontrolü kabadır, yanıtların tamamı bu yüzden raporda duruyor.
- **İlk canlı yanıtların düzelttiği promptlar:** ondalık virgül kuralı ve "gürültü" tanımı (z = 104 olan kazan olayına "gürültü olabilir" denmişti, artık ölçüt `severity_z`).

## 5. Deşarj limitleri

- **Kaynak konsolide resmî ek** (mevzuat.gov.tr, erişim 18.12.2026). Arama sonuçlarındaki 2004 metni eskidir: Tablo 10.2'de KOİ 400 yerine 300, Tablo 10.3'te 250 yerine 225, renk parametresi yeni.
- **Varsayılan Tablo 10.2** (dokunmuş kumaş terbiyesi). Tesis alt sektörü varsayımdır, `config/facility.yaml` içindeki `discharge_table` ile değişir. 10.3 ve 10.5 de dosyada.
- **Kapsam alıcı ortama deşarj.** Kanalizasyona deşarjda idarenin limitleri geçerlidir, araç bunu her yanıtta belirtir.

## 6. Arayüz

- **Grafikler Claude bağlantısı olmadan çalışır**, yalnız sohbet kapanır.
- **Düz akış haritası yerine 3B tesis görünümü (three.js).** Eski harita dönem ortalamasını gösteriyordu ve ay seçilince neredeyse her yer alarm rengindeydi. Yeni görünüm tek bir saati gösterir, zaman çubuğu ile ilerler.
- **Oynatma tarayıcıda çalışır.** Veri bir kez gönderilir, zaman ilerlerken Python yeniden çalışmaz. Geri dönen tek bilgi tıklanan sayaçtır.
- **WebGL yoksa sahne 2D canvas'a çizilir** (`software.js`). three.js kamera, geometri ve animasyonu yine hesaplar, yalnız son çizim ekran kartı olmadan yapılır. Geçiş otomatiktir. Hazır `SVGRenderer` her karede tüm üçgenleri yeniden çizeceği için elendi, burada üniteler kamera durduğu sürece önbellekten gelir.
- **Kaçak boruda tek bir noktaya çizilmez.** Sayaçlar yalnız bölgeyi ayırt eder, bu yüzden bölgenin bütün boruları işaretlenir. Renk her zaman simge ve yazıyla birlikte.
- **three.js ve yazı tipi repoda duruyor.** CDN yok, arayüz internetsiz açılır. Derleme adımı da yok. Bedeli repoda yaklaşık 750 KB'lık bir dosya.
- **PNG üretimi için yeni bağımlılık eklenmedi.** `make eval` etkileşimli HTML üretir, README görselleri tarayıcıdan alınmış ekran görüntüleridir.
