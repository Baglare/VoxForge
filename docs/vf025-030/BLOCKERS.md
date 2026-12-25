# Engeller ve bekleyenler

Hiçbiri modelsiz geliştirmeyi durdurmadı. Her satırda devam için tek adım var.

| Konu | Durum | Neden | Devam |
|---|---|---|---|
| Yeni motorların gerçek denemesi | WAITING_MODEL | Dosyaları siz indireceksiniz | [MODEL-DOWNLOAD-PLAN.md](../vf031-034/MODEL-DOWNLOAD-PLAN.md) |
| VoxCPM2 GGUF (F16, Q8) | WAITING_MODEL ve WAITING_RUNTIME | Program CUDA ile derlenmeli. Visual Studio 2026 C++ ve CMake kurulu, **NVIDIA CUDA Toolkit (nvcc) kurulu değil** | CUDA Toolkit kurun, sonra plandaki derleme komutları |
| MOSS-TTS v1.5 (8B) | BLOCKED | 17 GB, tam yükleme 8 GB karta sığmaz; doğrulanmış düşük bellek yolu yok | 8 GB için ölçülmüş bir yol çıkınca yeniden bakılır |
| MOSS-TTS Local v1.5 | BLOCKED | 9,12 GB, aynı neden | Aynı |
| Fish Drama 3 | BLOCKED (araştırma) | 41,5 GB; donanıma uygun değil | Yok |
| MSI/EXE kurulum dosyası | WAITING_RUNTIME | `electron-builder` önbellekte yok, indirme yasaktı | Taşınabilir ZIP yeterliyse gerekmez. Değilse electron-builder'ın kurulmasına izin verin |
| Kod imzası | BLOCKED | Sertifika yok | Sertifika kararı kullanıcınındır |
| Depo lisansı | Karar bekliyor | Kök LICENSE yok | Siz seçeceksiniz; o zamana kadar paket dağıtılmaz |
| Taranmış PDF (OCR) | WAITING_RUNTIME | OCR aracı kurulu değil | Metin katmanı olan PDF çalışır |
| Yerel dil modeliyle yönetmen | NOT_RUN | `gemma3:4b` ve `qwen3-vl:4b` diskte var, gece çalıştırılmadı | Yönetmen sayfasında modeli seçip **Modelden öneri al** |
| Dinleme kabulü | NEEDS_HUMAN_LISTENING | Otomatik ölçüm yerine geçmez | `MORNING-CHECKLIST.md` |

## Bilinen riskler

- `4d58561` ile `e8bab3c` arasındaki commit'ler tek başına açılmaz: `.gitignore` içindeki `models/` kuralı `voxforge/models` klasörünü dışarıda bırakmıştı. `9e1e184` düzeltti. Dalın son hâli temiz dışa aktarmadan sınandı.
- GGUF dönüşümü topluluk deposundandır; kartında yalnız Çince ve İngilizce yazar. Türkçe kalitesi ancak dinleyerek anlaşılır.
- Ekran okuyucuyla deneme yapılmadı.
- `.ai/*`, `.gitattributes` ve kök `.gitignore` içindeki commit'lenmemiş değişiklikler görevden önce vardı; dokunulmadı.
