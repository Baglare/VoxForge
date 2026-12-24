# Zaman çizelgesi, kitap ve dublaj (VF-029)

## Zaman çizelgesi

Ham take'ler yalnız okunur. Düzenlemeler projede küçük kayıtlar olarak durur: seviye, duraklama, pan, giriş/çıkış geçişi, kesim, eklenen sessizlik, kanal ayarı, solo ve sessiz. Her işlem geri alınır ve yinelenir. O arada başka ekrandan değişen satır ezilmez, bildirilir.

- **Kanallar:** Her karakter, anlatıcı ve ortam sesi ayrı kanaldır.
- **Kesim yalnız sessiz noktada yapılır.** Konuşmanın ortası reddedilir; o satır yeniden üretilir. Take değişirse eski kesim uygulanmaz ve "eskimiş" görünür.
- **Önizleme ile dışa aktarım aynıdır.** İkisi de aynı listeden, 48 kHz'de ve aynı kodla üretilir; bir aralığın önizlemesi son dosyadaki aynı aralıkla örnek örnek aynıdır.
- **Seviye raporu:** Tepe sınırına takılan artışlar istenen ve uygulanan dB ile yazılır. Kanalların toplamı sınırı aşarsa yumuşak koruma devreye girer ve taşan örnek sayısı bildirilir.
- Düzenlemesi olan proje eski Gradio ekranından aktarılınca da aynı üretici kullanılır.

## Dışa aktarım

| Biçim | Koşul |
|---|---|
| WAV | Her zaman. 4 GB sınırını aşan iş reddedilir; bölüm bölüm veya FLAC/M4B önerilir. |
| FLAC, MP3 | Yerel FFmpeg'de ilgili kodlayıcı varsa. |
| M4B | AAC ve bölüm başlıklarıyla. Süre ve bölüm sayısı ffprobe ile doğrulanır. |

Her aktarım SRT ve VTT ile gelir. Ses 5 saniyelik bloklarla akar. Dosya geçici klasörde yazılır ve bitince yerine taşınır; iptal veya hata eski dosyalara dokunmaz. Bölüm bölüm aktarımda değişmeyen bölümler yeniden üretilmez.

## Kitap içe aktarımı

TXT, DOCX, EPUB ve PDF (yalnız metin katmanı). PDF için yerel `pdftotext` kullanılır. Sütun, dipnot ve üst bilgi sırası karışabilir; bu uyarı hep gösterilir. Taranmış PDF reddedilir: **OCR yok (NOT_RUN)**. Özgün dosya projede aynen saklanır.

## Dublaj

1. SRT/VTT verilir veya yerel Whisper ile taslak çıkarılır. Taslağı kullanıcı düzeltir.
2. Çeviri satır satır yazılır ya da çevrilmiş altyazı dosyası alınır. Başlangıç zamanı tutmayan satır eşleştirilmez, bildirilir. Bulut çevirisi yoktur.
3. Repliklere ses atanır ve üretilir.
4. Çakışma, uzun kalan replik ve boş kalan süre satır satır yazılır. **Uydur**, perdeyi koruyan en çok ±%15 tempo uygular. Daha fazlası gerekiyorsa metni kısaltmanız veya başka take üretmeniz istenir.
5. Video veya ses dosyasının sesi ortam kanalına kopyalanabilir. Kaynak dosya değişmez. Kullanım hakkı seçilmeden dosya alınmaz.

Dudak eşleme, video üretimi, müzik veya efekt üretimi yoktur.

## Yedek

Ortam sesleri yedeğe girer; özgün dosyanın bilgisayardaki yolu girmez. Tempo ve efekt türevleri yedeğe girmez, gerekince yeniden üretilir. Eski projeler açılırken önce `project.sqlite.bak-v<sürüm>` kopyası alınır.
