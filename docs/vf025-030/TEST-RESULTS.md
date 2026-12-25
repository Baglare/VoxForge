# Test sonuçları

Durumlar: OFFLINE_PASS (modelsiz geçti), REAL_MODEL_PASS (kurulu modelle bu bilgisayarda çalıştı), NOT_RUN (denenmedi). Boş bırakılan ölçüm yoktur; ölçülmeyen her hücre NOT_RUN yazar.

## Otomatik testler

| Ne | Sonuç |
|---|---|
| Başlangıç, main `18d7899`, tam hafif takım | 191 test, exit 0 |
| Son tam takım, `9851e30` | 233 test, 232 geçti, 1 kaldı, exit 1 |
| Kalan testin düzeltilmiş hâli (`test_vf016_prosody`) | 16 test, exit 0 |
| Son koddan sonra değişen parçalar (`test_vf026_models`, `test_vf030_api`) | 17 test geçti |
| Dalın temiz dışa aktarımı (`git archive`), model ve masaüstü testleri | 16 test, exit 0 |
| Ruff, değişen dosyalar | temiz |
| TypeScript denetimi ve Vite derlemesi | temiz |

Kalan test bir hata değildi: VF-025 kayda duraklama kanıtı (`spans`, `boundaries`) ekledi, eski test kaydın eski biçimini bekliyordu. Test yeni alanları da denetleyecek şekilde güncellendi. Tam takım bundan sonra **bir kez daha koşulmadı**.

## Paketlere göre

| VF paketi | uygulama durumu | test sayısı / exit code | gerçek model | insan dinleme | kalan |
|---|---|---|---|---|---|
| 025 Kalite | OFFLINE_PASS | 11 / 0 | REAL_MODEL_PASS, yalnız 2 cümle | NEEDS_HUMAN_LISTENING | Eşiklerin gerçek kayıtlarda ayarı |
| 026 Modeller | OFFLINE_PASS | 12 / 0 | VoxCPM2 REAL_MODEL_PASS; yeni adaylar WAITING_MODEL | NOT_RUN | [MODEL-DOWNLOAD-PLAN.md](../vf031-034/MODEL-DOWNLOAD-PLAN.md) |
| 027 Oyun | OFFLINE_PASS | 5 / 0 | NOT_RUN | NEEDS_HUMAN_LISTENING | Sabah 3. adım |
| 028 Yönetmen | OFFLINE_PASS | 5 / 0 | Yerel dil modeli NOT_RUN | NOT_RUN | Sabah 3. adım |
| 029 Editör, kitap, dublaj | OFFLINE_PASS, gerçek FFmpeg ile | 5 / 0 | NOT_RUN | NEEDS_HUMAN_LISTENING | Sabah 6. adım |
| 030 Masaüstü | OFFLINE_PASS | 5 / 0 | Servis üzerinden VoxCPM2 REAL_MODEL_PASS; pencereden NOT_RUN | NOT_RUN | Sabah 1. ve 7. adım; kurulum dosyası WAITING_RUNTIME |

## Gerçek model ölçümü

Kurulu VoxCPM2, yeni masaüstü servisi üzerinden, yazılı tariften tasarlanan sesle. Kişisel kayıt kullanılmadı, indirme yapılmadı. Arka planda paketleme sürüyordu; süreler bu yüzden normalden uzun olabilir ve **kıyaslama değildir**.

| model/rev | ortam | dil | cold load | RTF | VRAM peak ayrım/reserved/toplam | CER/WER | benzerlik | dinleme | sonuç |
|---|---|---|---|---|---|---|---|---|---|
| VoxCPM2 `32279eff` | RTX 4060 Laptop, torch 2.15.0+cu134, bf16 | tr | 47,9 sn | 3,06 (ilk cümle, 3,6 sn ses hazırlığı dahil) | yükleme tepe 5064 MB / NOT_RUN / 6299 MB | 0 / 0 | 0,57 | NOT_RUN | Çalışıyor |
| VoxCPM2 `32279eff` | aynı | en | yüklüydü | 1,15 | aynı oturum / NOT_RUN / 6299 MB | 0 / 0 | 0,47 | NOT_RUN | Çalışıyor; denetim 560 ms beklenmedik duraklama buldu |
| XTTS-v2 | kurulu | tr, en | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | Dosya özetleri doğrulandı |
| Chatterbox V3 | kurulu | tr, en | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | Dosya özetleri doğrulandı |
| VoxCPM2 GGUF F16, Q8 | CUDA Toolkit yok | tr, en | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | WAITING_MODEL |
| MOSS-TTS-Nano ONNX, PyTorch | ortam yok | tr, en | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | WAITING_MODEL |
| FreyaTTS-small | VoxCPM2 ortamı | tr | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | WAITING_MODEL |

Toplam VRAM `nvidia-smi` değeridir ve masaüstünün kendi kullanımını (üretimden önce 656 MB) içerir. CER ve WER, "hâlâ/hala" düzeltmesinden sonraki değerlerdir; düzeltmeden önce Türkçe CER 0,0345 idi. Bu deneme VF-025'teki o kusuru ortaya çıkardı.

## Ekranlar

| Kontrol | Sonuç |
|---|---|
| Metin alma, üretim, düzenleme, geri alma, dışa aktarma (TEST sesiyle) | geçti |
| 1440, 1920 ve 760 piksel genişlik, %150 ölçek, koyu ve açık görünüm | taşma yok |
| Alt+rakam ile sayfa geçişi | geçti |
| Kelime ortasından kesme | reddedildi, beklenen davranış |
| Editörün kesme aracı gerçek konuşmada | NOT_RUN |
| Electron penceresi, ayrı masaüstünde | açıldı, üretim yaptı, kapanınca süreç kalmadı |
| Sayfadan Node erişimi, belirteci görme, dış adres, yeni pencere | hepsi kapalı |
| Ekran okuyucu | NOT_RUN |

## Eski projeler

Yedi gerçek projenin geçici kopyası v7'den v11'e yükseltildi. Eski tabloların tamamı satır satır aynı kaldı, yedek dosyası oluştu, asıl dosyaların özetleri değişmedi. Kopyalar silindi.

## Taşınabilir paket

`desktop/release/VoxForge-1.0.0-rc.1-win-x64-imzasiz.zip`, 215.245.257 bayt, 2.526 dosya, sürüm 1.0.0-rc.1, **imzasız**. Kaynağı `62efd64`.
SHA-256 `13e46ec7e0aa3929611ca5620127a519335db44bfcd9c55b54fcf28db0aa4d7a`

| Kontrol | Sonuç |
|---|---|
| ZIP temiz klasöre açıldı, CRC ve her dosyanın özeti içindeki listeyle karşılaştırıldı | geçti |
| Paketteki Python çekirdeği açtı | geçti |
| Kişisel veri, ses, model veya veritabanı taraması | bulunmadı |
| Penceresi ayrı masaüstünde çalıştı ve TEST sesi üretti | geçti, **bir önceki derlemeyle**; sonradan yalnız Modeller sayfasının metinleri ve model kaydı değişti |
| `run_desktop.ps1`, ayrı masaüstünde | pencereyi ve servisi açtı, kapanınca süreç kalmadı |
| `run_desktop.ps1 -Browser` | NOT_RUN, tarayıcınızı öne getirmemek için; aynı ekranlar yerleşik tarayıcıda denendi |
| Python kurulu olmayan başka bir bilgisayar | NOT_RUN |
| MSI/EXE kurulumu | WAITING_RUNTIME |
