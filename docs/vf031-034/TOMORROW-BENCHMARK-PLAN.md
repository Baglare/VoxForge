# Yarınki deneme planı

Bu gece yalnız altyapı hazırlandı. Aşağıdaki seslerin **hiçbiri üretilmedi ve dinlenmedi**. Her paket tek başına Claude'a verilebilir: kutudaki metni kopyalayın. Paketler kısa tutuldu; sırayla gitmeniz gerekmez, yalnız 1. paket model indirmeyi bekler.

## Ortak kurallar

- Aynı metin, aynı izinli referans kayıt, tohum `1234`, VoxCPM2 için CFG 2,0 ve 10 adım.
- Sonuçlar beş ayrı başlıkta yazılır, tek puanda toplanmaz: **hız** (RTF), **bellek** (VRAM), **metin doğruluğu** (CER/WER), **ses kimliği** (benzerlik), **doğallık** (yalnız sizin puanınız).
- Ölçülmeyen değer boş kalır. Deneme sesi (TEST) hiçbir başlıkta kanıt sayılmaz.
- Dinleme, adlar gizliyken yapılır. Altıdan az ses dinlendiyse sonuç "yeterince dinlenmedi" sayılır.
- Hiçbir sonuç varsayılan motoru veya ayarı kendiliğinden değiştirmez.

| Kayıt | Nerede |
|---|---|
| Cümleler, tohum, süre, RTF, VRAM, CER, WER, benzerlik, WAV özeti | `outputs/models/benchmarks/<tarih>/benchmark.json` ve `benchmark.md` |
| Dinleme odası: ayarlar, tohumlar, özetler, puanlar, adlar | `studio_projects/.listening/<oda>/room.json`, puanlama bitince **Dökümü al** ile de açılır |
| Projedeki seslerin üretim bilgisi | Sürüm klasöründeki `manifest.json` |

## İlk kısa deneme (25 Aralık 2026, dinlenmedi)

Üç Türkçe cümle, tohum 1234. Klonlayan iki model için referans, Freya'nın ürettiği yapay sestir; kişisel kayıt kullanılmadı. Üç cümle karar için yetmez.

| Motor | Metin hatası (CER): kısa / uzun / sayılı | Ses benzerliği | VRAM tepe |
|---|---|---|---|
| VoxCPM2 | 0,15 / 0 / 0,11 | 0,77 | 5,7 GB |
| MOSS-Nano ONNX (işlemci) | 0 / 0 / 0,29 | 0,68 | yok |
| FreyaTTS-small (tek sabit ses) | 0,15 / 0,19 / 0,54 | klonlamaz | 1,5 GB |

- Whisper sayıları rakamla yazabildiği için sayılı cümlenin hatası olduğundan yüksek çıkabilir. Freya'da ise ifade tekrarı duyuldu ("sokak lambalarını ve sokak lambaları").
- **Hız bu koşudan okunmaz.** Oyun, Blender ve canlı duvar kâğıdı açıktı; VoxCPM2 RTF 5,7 çıktı, boş kartta 1,2–1,5'tir. Aynı koşuda MOSS 2,8; ayrı koşuda Freya 0,39.
- Kayıtlar: `outputs/models/benchmarks/20261225-170602` ve `20261225-171242`.

## Paket 1 sonucu (25 Aralık 2026, dinlenmedi)

12 cümle, tohum 1234, referans kullanıcının onayıyla kendi `baglare` profili (32 sn). Klasör: `outputs/models/benchmarks/20261225-173729`.

| Motor | CER, 7 Türkçe | CER, 5 İngilizce | Ses benzerliği (12 cümle) |
|---|---|---|---|
| VoxCPM2 | 0,03 | 0,02 | 0,63 |
| MOSS-Nano ONNX | 0,53 | 0,02 | 0,51 |

- VoxCPM2'nin sayılı cümlelerdeki hatası yalnız Whisper'ın rakam yazmasıdır. Kalan iki fark: "Iğdır'dan" yerine "İdridan", "Işığın" yerine "İşin" duyuldu.
- MOSS bu sesle Türkçe metni bozuyor, sayılı cümlede konu dışı söz üretti. İngilizce metin doğru. Referans 9,2 saniyeye kısaltılınca da düzelmedi (`20261225-183444`; beş satırın ikisinde metin ölçülemedi).
- Ara karar: MOSS Türkçe için aday değil. Varsayılan VoxCPM2.
- Hız geçersiz: oyun ve Blender açıktı.

## Paket 1: Yeni modelin kabulü ve ortak cümleler

Önce [MODEL-DOWNLOAD-PLAN.md](MODEL-DOWNLOAD-PLAN.md) içindeki bir modeli kurun. Ortak metin 12 cümledir: 7 Türkçe, 5 İngilizce; kısa, uzun, sayı, özel isim, duygu ve anlatım. İngilizce de istediğiniz için `--lines` yazmayın; `--lines 3` yalnız ilk üç Türkçe cümleyi alır.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models check moss-nano-onnx --hash
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models benchmark --variants voxcpm2,moss-nano-onnx --asr --reference C:\yol\izinli_referans.wav
```

Tahmini süre: VoxCPM2 tarafı üretim ve denetimle yaklaşık 5 dakika (kabulde ölçülen RTF 1,2–1,5 ve cümle başına 9 saniyelik denetimden hesap). Yeni modelin hızı bilinmiyor.

> VoxForge deposunda `docs/vf031-034/TOMORROW-BENCHMARK-PLAN.md` içindeki Paket 1'i uygula. İndirdiğim model: `moss-nano-onnx`. İzinli referans kaydım: `<yol>`. Hiçbir şey indirme veya kurma. Önce dosyaları özetle denetle, sonra 12 cümleyi VoxCPM2 ile aynı koşuda karşılaştır. Hız, VRAM, CER/WER ve ses benzerliğini ayrı yaz, olmayan değeri boş bırak, doğallık için hüküm verme. Bellek yetmezse dur.

## Paket 2: Aynı kişi gibi mi, doğal mı (kör dinleme)

1. **Dinleme odası → Ses seçimi.** İki veya üç aday ekleyin: aynı ses, farklı motor.
2. İki Türkçe, iki İngilizce cümle yazın. Bir odada en çok 12 ses olur.
3. Hepsini doğallık, benzerlik, telaffuz ve oyunculuk için puanlayın, sonra **Adları aç**.

> Dinleme odasındaki son ses seçimi karşılaştırmasını oku. Puanlarımı aday aday özetle, ölçümlerle benim puanlarımı ayrı tablolarda ver. Projelerimde hiçbir sesi değiştirme.

## Paket 3: Karakter ayarı (6 ses)

**Dinleme odası → Karakter ayarı.** Bir ses ve en çok iki değişiklik seçin: CFG 1,7 · CFG 2,4 · 15 adım · başka tohum. Tek dilde 3 cümle × 2 ayar = 6 ses; iki değişiklikle 9, iki dil ve iki değişiklikle 12 ses olur. Kör puanlayın.

> Dinleme odasındaki son karakter ayarı karşılaştırmasını oku. Altıdan az ses puanlandıysa "yeterince dinlenmedi" de. Şimdiki ayar (CFG 2,0, 10 adım) ile farkı yaz, varsayılanı değiştirme.

## Paket 4: 60–90 saniyelik çok karakterli sahne

Sahne hazır: `examples/scene/gozlemevi_tr.json`. Özgün metin, 17 replik, 4 rol, tahminen 76 saniye.

1. **Dinleme odası → Sahne → Hazır sahne dosyası al**, motor VoxCPM2. Yeni bir oyun projesi açılır.
2. Dört role ses verin, repliklerin hepsini üretin. İncele adımında şüphelileri dinleyin.
3. **Editör → Ses sonu işlemi** bölümünde "Anlatıcı / sesli kitap" seçin. Önerilen kazançları isterseniz onaylayın.
4. **Dinleme odası → Sahne** ile projeyi seçin. Üç hâl hazırlanır ve adları gizlenir:

| Hâl | Ne değişir |
|---|---|
| Ham kayıtlar | Hiçbir şey |
| Şimdiki düzenleme | Duraklamalar ve editör ayarları |
| Önerilen mastering | Aynı kayıtlar + ses sonu işlemi |

Üçünde de sesler, metinler ve seçili kayıtlar aynıdır; fark yalnız işlemededir. Böylece eski ve yeni kalite zinciri, modelden bağımsız karşılaştırılır.

> `gozlemevi_tr.json` sahnesiyle hazırladığım proje: `<ad>`. Seslerin hepsi üretildi mi, süreklilik uyarısı var mı bak. Şüpheli satırları listele, otomatik değiştirme. Sahne karşılaştırmasındaki puanlarımı, LUFS ve gerçek tepe değerlerini ayrı ayrı yaz.

## Paket 5: Oyun paketi gerçek sesle

`examples/localization/ornek_diyalog.csv` 8 anahtar, iki dil, 16 satırdır.

1. Projeyi VoxCPM2 ile açın, tabloyu alın, sesleri verin, üretin.
2. Sürüm 1'i **boş bir deneme klasörüne** yazın.
3. Tabloda iki metni değiştirip yeniden alın. Beklenen: yalnız o iki satır üretilir, diğer WAV özetleri aynı kalır.
4. Sürüm 2'yi yazın, farkı görün, **Bu sürüme dön** ile sürüm 1'e dönün.

> `<ad>` projesinin iki sürümünü karşılaştır: kaç replik yeniden üretildi, değişmeyen WAV özetleri aynı mı, eski sürüme dönünce klasör manifestle uyuşuyor mu? Oyun deposuna hiçbir şey yazma.

## Paket 6: Yalnız performans

Hız ölçerken oyun, tarayıcı videosu ve başka ekran kartı işi kapalı olsun. Daha önce oyun açıkken RTF 3,5–5,5, boş kartta 1,2–1,5 ölçüldü.

> Paket 1'in komutunu başka ekran kartı işi yokken bir kez daha çalıştır. Yalnız yükleme süresi, sıcak RTF ortancası, VRAM tepesi ve işlemci süresini önceki koşuyla yan yana yaz. Uzun soak veya tekrar koşusu yapma.

## Sonuç tablosu

| Motor / ayar | Hız (RTF) | VRAM | CER / WER | Ses benzerliği | Doğallık (siz) | Karar |
|---|---|---|---|---|---|---|
| VoxCPM2, şimdiki ayar | | | | | | |
| | | | | | | |

Bir aday varsayılan olabilir demek için şunların hepsi gerekir: aynı koşuda VoxCPM2 ile karşılaştırılmış olması, bütün satırların bitmesi, metin hatasının en çok 0,01 fazla olması, yüksek güvenli sorun çıkmaması, kör dinleme ve lisans onayı.
