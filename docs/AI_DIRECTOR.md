# AI Director ve karakter kartları (VF-028)

Yönetmen, metindeki her satır için düzenlenebilir bir plan tutar: konuşan, tür (anlatı, konuşma, iç ses), dil, duygu, yoğunluk, söyleyiş, tempo, vurgu, duraklama, güven ve gerekçe. Kaynak metin hiçbir adımda değişmez.

## Öneri kaynakları

| Kaynak | Etiket | Not |
|---|---|---|
| Kurallar | `rules` | Varsayılan. Model çalışmaz; arayüz buna yapay zekâ demez. |
| Yerel model | `model:<ad>` | Yalnız kullanıcı seçerse. Diskte kurulu bir Ollama modeli, 127.0.0.1 üzerinden, CPU'da. |
| Elle | `manual` | Satırı kilitler. |

Kurallar konuşanı yalnız açık etiketten (`Mira:`) veya ad veren konuşma ekinden (`dedi Mira`, `said Mira`) atar. `dedi Mira'ya` seslenileni gösterir ve atama yapmaz. Zamirli, adsız veya yalnız sırayla anlaşılan konuşma **belirsiz** kalır; varsa aday gösterilir.

Yerel model kitap metnini yalnız veri olarak alır. Araç, dosya veya ağ erişimi yoktur. Yanıt katı şemadan geçer: bilinmeyen satır, karakter veya alan bütün yanıtı düşürür. İki deneme sonrası hata verilir, eski öneriler değişmez ve kural sonucu model sonucu gibi gösterilmez. VoxForge Ollama'yı başlatmaz ve model indirmez.

## Onay, kilit ve geri alma

- Onay, motorun gerçekten yapabildiğini uygular: karakter sesi, dil ve duraklama.
- Duygu, söyleyiş ve tempo not olarak kalır. VoxCPM2'de istenirse yazılı yönergeye çevrilir; bu **deneyseldir**. Üç replikli VF-022 pilotunda dinleyici puanı alınmadı. XTTS ve Chatterbox'ta seçenek reddedilir. Ultimate Cloning ile yönerge birlikte kullanılamaz.
- Vurgu her motorda yalnız nottur.
- Onaylanan, reddedilen ve elle düzenlenen satırlara yeni öneri yazılmaz. Metni değişen satır "eskimiş" sayılır.
- Bütün işlemler geri alınır ve yinelenir. O arada başka yerde değişen satır ezilmez, bildirilir.
- Konuşma ve anlatı aynı satırdaysa **böl** iki satır yapar; **birleştir** eski satırı ve eski sesini geri getirir.

## Karakter kartları

Kart; ad, takma adlar, tanım, dil başına ana kayıt ve oyunculuk kayıtlarından oluşur. Her kayıt değişmez bir sürümdür ve kullanım izni ister: kendi sesim, açık izin, lisans veya özgün tasarım. Projeler kendi kopyasını taşır; kartın sonradan değişmesi biten sesi etkilemez. Kimlik ve duygu puanları ayrıdır: güçlü duygu veren bir kayıt başka biri gibi duyulabilir.

Oyunculuk kaydı yalnız istenirse ve aynı dilde seçilir. Başka motorla kendiliğinden klonlama yoktur.

## Örnek ve doğrulanmayanlar

[`examples/director/ornek_kesit.txt`](../examples/director/ornek_kesit.txt) özgün bir metindir: bir anlatıcı, Mira ve Deniz; iç alıntı, İngilizce cümle ve talimata benzeyen bir not içerir.

Yerel modelle gerçek öneri denemesi yapılmadı (`READY_FOR_MODEL_TEST`). Oyunculuğun kulakla kabulü yapılmadı (`NEEDS_HUMAN_LISTENING`).
