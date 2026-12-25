# VF-026: Model kaydı ve yerel karşılaştırma

VoxForge model indirmez. Hangi modelin hangi dosyaları istediği `voxforge/models/manifests.json` içinde yazar;
`voxforge/models/registry.py` bunu diskteki dosyalarla ve çalışma ortamıyla karşılaştırır.

## Durumlar

| Durum | Anlamı |
|---|---|
| `WAITING_MODEL` | En az bir dosya yok; eksik adlar listelenir |
| `INVALID` | Dosya var ama boyutu/özeti yanlış veya kayıt şeması bozuk |
| `WAITING_RUNTIME` | Dosyalar tamam; Python ortamı, çalışma kodu veya derlenmiş program eksik |
| `READY_FOR_MODEL_TEST` | Her şey yerinde; bu dosyalarla gerçek sentez henüz kaydedilmedi |
| `REAL_MODEL_PASS` | Tam bu dosyalarla gerçek sentez başarıyla bitti. Dosya değişirse durum geri düşer |
| `BLOCKED` | Yalnız araştırma veya varsayılanla aynı dosyalar |

Dosyayı bulmak kurulu saymak için yetmez: `installed` ancak SHA özetleri tutunca doğru olur. Büyük dosyalarda
SHA-256, küçük metin/kod dosyalarında Hub'ın verdiği git blob SHA-1'i kullanılır. İlk yüklemede özetler
hesaplanır; sonuç `outputs/models/state.json` içinde tutulur ve dosya değişene kadar yeniden okunmaz.

## Komutlar

```powershell
.\.venv\Scripts\python.exe -m voxforge.models list
.\.venv\Scripts\python.exe -m voxforge.models plan
.\.venv\Scripts\python.exe -m voxforge.models check moss-nano-onnx --hash
.\.venv\Scripts\python.exe -m voxforge.models path moss-nano-onnx "D:\Modeller\MOSS-TTS-Nano-ONNX"
.\.venv\Scripts\python.exe -m voxforge.models benchmark --variants voxcpm2,moss-nano-onnx --reference referans.wav --asr
```

## Ağ kapalı

Her worker `HF_HUB_OFFLINE=1` ve `TRANSFORMERS_OFFLINE=1` ile açılır. Ayrıca süreç içinde `voxforge/offline.py`
loopback dışındaki bütün bağlantıları reddeder; eksik dosya indirme değil, açık hata olur.

## Kimlik ve önbellek

Yeni motorların kimliği model, revizyon, kuantizasyon, yükleyici ve cihazı içerir
(`…@169f64d8…+Q8_0#voxcpm2-gguf/cuda`). Bu kimlik ses önbelleği anahtarına girdiği için F16 ile Q8 veya CPU ile
GPU çıktısı karışmaz. Eski `voxcpm2` ve `xtts` kimlikleri değişmedi; eski sesler geçerli kalır.

## Tek GPU

Yüklü model `C:\AvenoxData\Runtimes\VoxForge\gpu.lock` kilidini tutar. İkinci VoxForge süreci 30 saniye sırada
bekler, sonra açık hata verir. Kilidi tutan süreç kapanırsa Windows kilidi kaldırır. Uygulama çökerse worker da
kapanır (Windows job object).

## Karşılaştırma ve varsayılan olma koşulları

RTF = sentez süresi / ses süresi; model yükü ayrı sütundadır. Ölçülmeyen hücre boştur, sıfır yazılmaz. Bellek
yetmezse koşu durur ve başka model denenmez. Bir aday şu koşulların **hepsini** sağlamadan varsayılan olmaz:

1. Aynı koşuda VoxCPM2 ile karşılaştırılmış ve bütün satırlar tamamlanmış.
2. Ortalama CER, VoxCPM2'den en çok 0,01 kötü; yüksek güvenli sorunlu satır yok.
3. Kör insan dinlemesi yapılmış.
4. Lisansın kullanım amacına uygunluğu insan tarafından onaylanmış.

Tek bir metrik yetmez ve seçim hiçbir zaman kendiliğinden değişmez. Başka modelin sesi aynı kişi gibi çıkmayabilir.

## Durum (2026-12-25)

- Yerel VoxCPM2 `32279eff`, XTTS-v2 ve Chatterbox V3 dosyaları resmî özetlerle doğrulandı.
- VoxCPM2 `7936080b`, `32279eff` ile README dışında bayt bayt aynı. İndirme gerekmez.
- MOSS-Nano ONNX ve Freya gerçek ağırlıkla üçer Türkçe cümle üretti. GGUF ve MOSS-Nano PyTorch adaptörleri resmî kaynak koda göre yazıldı, **gerçek ağırlıkla çalıştırılmadı**.
- `voxcpm2-cli` Windows'ta metni komut satırından okur. UTF-8 kod sayfası gömülmezse Türkçe harfler bozulur; kayıt
  bu yüzden `runtime/utf8-codepage.manifest` ile derlenmemiş programı reddeder.
