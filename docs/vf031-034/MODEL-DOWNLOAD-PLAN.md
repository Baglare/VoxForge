# Model indirme planı

**Güncelleme, 25 Aralık 2026 akşamı:** Kullanıcının isteğiyle MOSS-TTS-Nano ONNX ve FreyaTTS-small bu plandaki sürümlerden indirildi, özetleri tuttu ve ikisi de gerçek ses üretti. Aşağıda onların bölümünde yazan WAITING_MODEL indirmeden önceki durumdur. GGUF ve MOSS-Nano PyTorch indirilmedi. İlk ölçümler: [TOMORROW-BENCHMARK-PLAN.md](TOMORROW-BENCHMARK-PLAN.md).

İki gece turunda hiçbir model indirilmemişti. 25 Aralık 2026'da C: sürücüsünde 94 GB boş alan vardı.

Plandaki sürümler ve dosya adları `voxforge/models/manifests.json` ile karşılaştırıldı: eksik veya farklı olan yok. Adreslerin bugün hâlâ açık olduğu ağ kapalı olduğu için denetlenmedi.

Komutları VoxForge klasöründe, sırayla çalıştırın. Aynı bilgiler programın **Modeller** sayfasında ve `voxforge/models/manifests.json` dosyasında, her dosyanın boyutu ve özetiyle durur.

## Önerilen sıra

1. **MOSS-TTS-Nano ONNX.** En küçük ve derleme istemeyen aday; işlemcide çalışır. Ses klonlar, bu yüzden izinli bir referans kayıt ister.
2. **FreyaTTS-small** (isteğe bağlı). Tek sabit konuşmacı, yalnız Türkçe. Python ortamı zaten kurulu olan VoxCPM2 ortamıdır.
3. **VoxCPM2 GGUF.** Asıl merak edilen aday, fakat önce NVIDIA CUDA Toolkit kurulmalı; bu bilgisayarda yok. Q8, F16 ile aynı ses çözücüyü kullanır, ikisi birlikte 6,9 GB civarındadır.
4. **MOSS-TTS-Nano PyTorch** yalnız ONNX sonucu ilginç çıkarsa. Bu depo `pytorch_model.bin` ve depo içi Python kodu içerir; sürüm sabitlidir ve özetler denetlenir, yine de ONNX daha temiz seçenektir.

**İndirmeyin:** VoxCPM2 `7936080b`. README dışında kurulu `32279eff` sürümüyle bayt bayt aynıdır; kanıtı aşağıda. MOSS v1.5, MOSS Local v1.5 ve Fish Drama 3 bu ekran kartı için şimdilik kapalıdır.

## VoxCPM2 neden yeniden indirilmiyor

Kayıttaki iki sürümün yedi dosyasının boyutu ve özeti tek tek aynı. Kurulu ağırlık dosyasının özeti 25 Aralık 2026'da diskten yeniden hesaplandı:

| Dosya | Boyut | SHA-256 | Kurulu dosya | `7936080b` kaydı |
|---|---|---|---|---|
| `model.safetensors` | 4.580.080.592 bayt | `f7f964cfa9da23653baec6e6f7750719977ad944ed9f95fe52fe3a620506891d` | aynı | aynı |
| `audiovae.pth` | 376.951.122 bayt | `94b5d51e107e0507d4acc976cfdadb64edd6fd06d1f751dadbf2fd1594274bf1` | bu turda yeniden hesaplanmadı | aynı |

Yeni sürümü indirmek 4,6 GB harcar ve sesi değiştirmez.

## Elle doğrulama

İndirme bitince her model için iki adım yeter:

1. **Modeller** sayfasında **Dosyaları denetle** ya da `voxforge.models check KİMLİK --hash`. Eksik, yanlış boyutlu ve içeriği farklı dosyalar tek tek yazılır.
2. Durum "Kurulu, doğrulanmadı" olunca üç cümlelik deneme. Ses üretilirse durum "Kurulu, çalıştı" olur. Bu, sesin güzel olduğu anlamına gelmez.

## MOSS-TTS-Nano 100M (ONNX)

- Kimlik: `moss-nano-onnx`, durum: WAITING_MODEL
- Kaynak: https://huggingface.co/OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX
- Sürüm: `1a901c370ea95b087bb36ed0b6e227c51c9801ef`
- Ek depo: https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX `ceff0d0749bfb3fa2d61149794ec6feef0d1e1ae`
- Çalışma kodu: https://github.com/OpenMOSS/MOSS-TTS-Nano `dc75ef90620157bc73cd2950614c79b4eba3ee01`
- İndirilecek: 763 MB, toplam 763 MB
- Klasör: `C:\AvenoxData\Models\VoxForge\MOSS-TTS-Nano-ONNX`
- Diller: tr, en. Ses klonlama: var. Varsayılan cihaz: cpu
- Lisans: kod apache-2.0, ağırlık apache-2.0, ses çözücü apache-2.0. Ticari kullanım doğrulanmadı. Model kartındaki lisans; klonlanan sesin izni ayrıca gerekir.

| Dosya | Boyut |
|---|---|
| `MOSS-TTS-Nano-100M-ONNX/browser_poc_manifest.json` | 503,4 KB |
| `MOSS-TTS-Nano-100M-ONNX/moss_tts_decode_step.onnx` | 291,5 KB |
| `MOSS-TTS-Nano-100M-ONNX/moss_tts_global_shared.data` | 441 MB |
| `MOSS-TTS-Nano-100M-ONNX/moss_tts_local_cached_step.onnx` | 53,7 KB |
| `MOSS-TTS-Nano-100M-ONNX/moss_tts_local_decoder.onnx` | 49,2 KB |
| `MOSS-TTS-Nano-100M-ONNX/moss_tts_local_fixed_sampled_frame.onnx` | 471,3 KB |
| `MOSS-TTS-Nano-100M-ONNX/moss_tts_local_shared.data` | 230 MB |
| `MOSS-TTS-Nano-100M-ONNX/moss_tts_prefill.onnx` | 283,3 KB |
| `MOSS-TTS-Nano-100M-ONNX/tokenizer.model` | 470,9 KB |
| `MOSS-TTS-Nano-100M-ONNX/tts_browser_onnx_meta.json` | 4,5 KB |
| `MOSS-Audio-Tokenizer-Nano-ONNX/codec_browser_onnx_meta.json` | 17,0 KB |
| `MOSS-Audio-Tokenizer-Nano-ONNX/moss_audio_tokenizer_decode_full.onnx` | 681,9 KB |
| `MOSS-Audio-Tokenizer-Nano-ONNX/moss_audio_tokenizer_decode_shared.data` | 44 MB |
| `MOSS-Audio-Tokenizer-Nano-ONNX/moss_audio_tokenizer_decode_step.onnx` | 351,4 KB |
| `MOSS-Audio-Tokenizer-Nano-ONNX/moss_audio_tokenizer_encode.data` | 45 MB |
| `MOSS-Audio-Tokenizer-Nano-ONNX/moss_audio_tokenizer_encode.onnx` | 815,8 KB |

İndirme ve kurulum:

```powershell
.\.venv\Scripts\hf.exe download OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX browser_poc_manifest.json moss_tts_decode_step.onnx moss_tts_global_shared.data moss_tts_local_cached_step.onnx moss_tts_local_decoder.onnx moss_tts_local_fixed_sampled_frame.onnx moss_tts_local_shared.data moss_tts_prefill.onnx tokenizer.model tts_browser_onnx_meta.json --revision 1a901c370ea95b087bb36ed0b6e227c51c9801ef --local-dir C:\AvenoxData\Models\VoxForge\MOSS-TTS-Nano-ONNX\MOSS-TTS-Nano-100M-ONNX
```

```powershell
.\.venv\Scripts\hf.exe download OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX codec_browser_onnx_meta.json moss_audio_tokenizer_decode_full.onnx moss_audio_tokenizer_decode_shared.data moss_audio_tokenizer_decode_step.onnx moss_audio_tokenizer_encode.data moss_audio_tokenizer_encode.onnx --revision ceff0d0749bfb3fa2d61149794ec6feef0d1e1ae --local-dir C:\AvenoxData\Models\VoxForge\MOSS-TTS-Nano-ONNX\MOSS-Audio-Tokenizer-Nano-ONNX
```

```powershell
git clone https://github.com/OpenMOSS/MOSS-TTS-Nano C:\AvenoxData\Runtimes\VoxForge\MOSS-TTS-Nano
```

```powershell
git -C C:\AvenoxData\Runtimes\VoxForge\MOSS-TTS-Nano checkout dc75ef90620157bc73cd2950614c79b4eba3ee01
```

```powershell
py -3.12 -m venv C:\AvenoxData\Environments\VoxForge-bench-moss-nano
```

```powershell
C:\AvenoxData\Environments\VoxForge-bench-moss-nano\Scripts\python.exe -m pip install torch==2.7.0 torchaudio==2.7.0 transformers==4.57.1 onnxruntime sentencepiece soundfile numpy
```

Denetleme, sonra üç cümlelik kısa deneme:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models check moss-nano-onnx --hash
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models benchmark --variants moss-nano-onnx --lines 3 --asr --reference C:\yol\izinli_referans.wav
```

## FreyaTTS-small

- Kimlik: `freya-small`, durum: WAITING_MODEL
- Kaynak: https://huggingface.co/freyavoice/freya-tts-small
- Sürüm: `fd42f4f23a4f477f24138eb487ff0226b9e56913`
- Ek depo: https://huggingface.co/openbmb/VoxCPM2 `32279effe8c19989596f05d353d1447f51d9e915` (dosya zaten kurulu VoxCPM2'den alınır)
- Çalışma kodu: https://github.com/freyavoiceai/FreyaTTS `146d36c1cb6660646be57d31339db4eed9315de3`
- İndirilecek: 733 MB, toplam 1,11 GB
- Klasör: `C:\AvenoxData\Models\VoxForge\FreyaTTS-small`
- Diller: tr. Ses klonlama: yok. Varsayılan cihaz: cuda
- Lisans: kod apache-2.0, ağırlık apache-2.0, ses çözücü apache-2.0. Ticari kullanım doğrulanmadı. Model kartındaki lisans; klonlanan sesin izni ayrıca gerekir.

| Dosya | Boyut |
|---|---|
| `config.json` | 0,1 KB |
| `model.safetensors` | 733 MB |

İndirme ve kurulum:

```powershell
.\.venv\Scripts\hf.exe download freyavoice/freya-tts-small config.json model.safetensors --revision fd42f4f23a4f477f24138eb487ff0226b9e56913 --local-dir C:\AvenoxData\Models\VoxForge\FreyaTTS-small
```

```powershell
git clone https://github.com/freyavoiceai/FreyaTTS C:\AvenoxData\Runtimes\VoxForge\FreyaTTS
```

```powershell
git -C C:\AvenoxData\Runtimes\VoxForge\FreyaTTS checkout 146d36c1cb6660646be57d31339db4eed9315de3
```

Denetleme, sonra üç cümlelik kısa deneme:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models check freya-small --hash
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models benchmark --variants freya-small --lines 3 --asr
```

## VoxCPM2 GGUF Q8_0

- Kimlik: `voxcpm2-gguf-q8`, durum: WAITING_MODEL
- Kaynak: https://huggingface.co/DennisHuang648/VoxCPM2-GGUF
- Sürüm: `169f64d8b98bbaab1761e4ca3a83e6af653456cc`
- Çalışma kodu: https://github.com/tc-mb/llama.cpp-omni `410b7f162c9a44e690c6b6b0967e628a9f1c53ed`
- İndirilecek: 3,55 GB, toplam 3,55 GB
- Klasör: `C:\AvenoxData\Models\VoxForge\VoxCPM2-GGUF`
- Diller: tr, en. Ses klonlama: var. Varsayılan cihaz: cuda
- Lisans: kod mit, ağırlık apache-2.0, ses çözücü apache-2.0. Ticari kullanım doğrulanmadı. GGUF dönüşümü topluluk deposudur (OpenBMB README'si bağlar); kartında yalnız zh/en yazar. Türkçe kalitesi doğrulanmadı.

| Dosya | Boyut |
|---|---|
| `VoxCPM2-BaseLM-Q8_0.gguf` | 1,73 GB |
| `VoxCPM2-Acoustic-F16.gguf` | 1,83 GB |

İndirme ve kurulum:

```powershell
.\.venv\Scripts\hf.exe download DennisHuang648/VoxCPM2-GGUF VoxCPM2-BaseLM-Q8_0.gguf VoxCPM2-Acoustic-F16.gguf --revision 169f64d8b98bbaab1761e4ca3a83e6af653456cc --local-dir C:\AvenoxData\Models\VoxForge\VoxCPM2-GGUF
```

```powershell
git clone https://github.com/tc-mb/llama.cpp-omni C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni
```

```powershell
git -C C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni checkout 410b7f162c9a44e690c6b6b0967e628a9f1c53ed
```

```powershell
cmake -S C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni -B C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni\build -DGGML_CUDA=ON "-DCMAKE_EXE_LINKER_FLAGS=/MANIFEST:EMBED /MANIFESTINPUT:C:\AvenoxBrain\Projects\VoxForge\runtime\utf8-codepage.manifest"
```

```powershell
cmake --build C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni\build --config Release --target voxcpm2-cli -j
```

Denetleme, sonra üç cümlelik kısa deneme:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models check voxcpm2-gguf-q8 --hash
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models benchmark --variants voxcpm2-gguf-q8 --lines 3 --asr --reference C:\yol\izinli_referans.wav
```

## VoxCPM2 GGUF F16

- Kimlik: `voxcpm2-gguf-f16`, durum: WAITING_MODEL
- Kaynak: https://huggingface.co/DennisHuang648/VoxCPM2-GGUF
- Sürüm: `169f64d8b98bbaab1761e4ca3a83e6af653456cc`
- Çalışma kodu: https://github.com/tc-mb/llama.cpp-omni `410b7f162c9a44e690c6b6b0967e628a9f1c53ed`
- İndirilecek: 5,07 GB, toplam 5,07 GB
- Klasör: `C:\AvenoxData\Models\VoxForge\VoxCPM2-GGUF`
- Diller: tr, en. Ses klonlama: var. Varsayılan cihaz: cuda
- Lisans: kod mit, ağırlık apache-2.0, ses çözücü apache-2.0. Ticari kullanım doğrulanmadı. GGUF dönüşümü topluluk deposudur (OpenBMB README'si bağlar); kartında yalnız zh/en yazar. Türkçe kalitesi doğrulanmadı.

| Dosya | Boyut |
|---|---|
| `VoxCPM2-BaseLM-F16.gguf` | 3,25 GB |
| `VoxCPM2-Acoustic-F16.gguf` | 1,83 GB |

İndirme ve kurulum:

```powershell
.\.venv\Scripts\hf.exe download DennisHuang648/VoxCPM2-GGUF VoxCPM2-BaseLM-F16.gguf VoxCPM2-Acoustic-F16.gguf --revision 169f64d8b98bbaab1761e4ca3a83e6af653456cc --local-dir C:\AvenoxData\Models\VoxForge\VoxCPM2-GGUF
```

```powershell
git clone https://github.com/tc-mb/llama.cpp-omni C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni
```

```powershell
git -C C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni checkout 410b7f162c9a44e690c6b6b0967e628a9f1c53ed
```

```powershell
cmake -S C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni -B C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni\build -DGGML_CUDA=ON "-DCMAKE_EXE_LINKER_FLAGS=/MANIFEST:EMBED /MANIFESTINPUT:C:\AvenoxBrain\Projects\VoxForge\runtime\utf8-codepage.manifest"
```

```powershell
cmake --build C:\AvenoxData\Runtimes\VoxForge\llama.cpp-omni\build --config Release --target voxcpm2-cli -j
```

Denetleme, sonra üç cümlelik kısa deneme:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models check voxcpm2-gguf-f16 --hash
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models benchmark --variants voxcpm2-gguf-f16 --lines 3 --asr --reference C:\yol\izinli_referans.wav
```

## MOSS-TTS-Nano 100M (PyTorch)

- Kimlik: `moss-nano`, durum: WAITING_MODEL
- Kaynak: https://huggingface.co/OpenMOSS-Team/MOSS-TTS-Nano-100M
- Sürüm: `06763950eac213fec40672af7aed85b025716a59`
- Ek depo: https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano `6aa02b01e445cc585582cf0ba480bc3ea6c8dd68`
- Çalışma kodu: https://github.com/OpenMOSS/MOSS-TTS-Nano `dc75ef90620157bc73cd2950614c79b4eba3ee01`
- İndirilecek: 323 MB, toplam 323 MB
- Klasör: `C:\AvenoxData\Models\VoxForge\MOSS-TTS-Nano`
- Diller: tr, en. Ses klonlama: var. Varsayılan cihaz: cuda
- Lisans: kod apache-2.0, ağırlık apache-2.0, ses çözücü apache-2.0. Ticari kullanım doğrulanmadı. Model kartındaki lisans; klonlanan sesin izni ayrıca gerekir.

| Dosya | Boyut |
|---|---|
| `MOSS-TTS-Nano-100M/__init__.py` | 0,8 KB |
| `MOSS-TTS-Nano-100M/config.json` | 5,2 KB |
| `MOSS-TTS-Nano-100M/configuration_moss_tts_nano.py` | 5,0 KB |
| `MOSS-TTS-Nano-100M/gpt2_decoder.py` | 26,6 KB |
| `MOSS-TTS-Nano-100M/modeling_moss_tts_nano.py` | 111,0 KB |
| `MOSS-TTS-Nano-100M/prompting.py` | 2,7 KB |
| `MOSS-TTS-Nano-100M/pytorch_model.bin` | 235 MB |
| `MOSS-TTS-Nano-100M/special_tokens_map.json` | 0,6 KB |
| `MOSS-TTS-Nano-100M/tokenization_moss_tts_nano.py` | 3,6 KB |
| `MOSS-TTS-Nano-100M/tokenizer.model` | 470,9 KB |
| `MOSS-TTS-Nano-100M/tokenizer_config.json` | 1,1 KB |
| `MOSS-Audio-Tokenizer-Nano/__init__.py` | 0,1 KB |
| `MOSS-Audio-Tokenizer-Nano/config.json` | 7,4 KB |
| `MOSS-Audio-Tokenizer-Nano/configuration_moss_audio_tokenizer.py` | 19,2 KB |
| `MOSS-Audio-Tokenizer-Nano/model-00001-of-00001.safetensors` | 88 MB |
| `MOSS-Audio-Tokenizer-Nano/model.safetensors.index.json` | 34,3 KB |
| `MOSS-Audio-Tokenizer-Nano/modeling_moss_audio_tokenizer.py` | 138,8 KB |

İndirme ve kurulum:

```powershell
.\.venv\Scripts\hf.exe download OpenMOSS-Team/MOSS-TTS-Nano-100M __init__.py config.json configuration_moss_tts_nano.py gpt2_decoder.py modeling_moss_tts_nano.py prompting.py pytorch_model.bin special_tokens_map.json tokenization_moss_tts_nano.py tokenizer.model tokenizer_config.json --revision 06763950eac213fec40672af7aed85b025716a59 --local-dir C:\AvenoxData\Models\VoxForge\MOSS-TTS-Nano\MOSS-TTS-Nano-100M
```

```powershell
.\.venv\Scripts\hf.exe download OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano __init__.py config.json configuration_moss_audio_tokenizer.py model-00001-of-00001.safetensors model.safetensors.index.json modeling_moss_audio_tokenizer.py --revision 6aa02b01e445cc585582cf0ba480bc3ea6c8dd68 --local-dir C:\AvenoxData\Models\VoxForge\MOSS-TTS-Nano\MOSS-Audio-Tokenizer-Nano
```

```powershell
git clone https://github.com/OpenMOSS/MOSS-TTS-Nano C:\AvenoxData\Runtimes\VoxForge\MOSS-TTS-Nano
```

```powershell
git -C C:\AvenoxData\Runtimes\VoxForge\MOSS-TTS-Nano checkout dc75ef90620157bc73cd2950614c79b4eba3ee01
```

```powershell
py -3.12 -m venv C:\AvenoxData\Environments\VoxForge-bench-moss-nano
```

```powershell
C:\AvenoxData\Environments\VoxForge-bench-moss-nano\Scripts\python.exe -m pip install torch==2.7.0 torchaudio==2.7.0 transformers==4.57.1 onnxruntime sentencepiece soundfile numpy
```

Denetleme, sonra üç cümlelik kısa deneme:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models check moss-nano --hash
```

```powershell
.\.venv\Scripts\python.exe -X utf8 -m voxforge.models benchmark --variants moss-nano --lines 3 --asr --reference C:\yol\izinli_referans.wav
```

## Kapalı adaylar

| Aday | Boyut | Neden |
|---|---|---|
| MOSS-TTS v1.5 (8B) `e67c3af90c53` https://huggingface.co/OpenMOSS-Team/MOSS-TTS-v1.5 | 17,00 GB | 17 GB ağırlık 8 GB karta sığmaz. README'deki 8 GB düzeni MOSS-TTS 1.0 GGUF hattına ait; v1.5 için doğrulanmadı. |
| MOSS-TTS Local Transformer v1.5 (4B) `d6c6076c1640` https://huggingface.co/OpenMOSS-Team/MOSS-TTS-Local-Transformer-v1.5 | 9,12 GB | 9,1 GB ağırlık 8 GB karta tam sığmaz ve ayrıca MOSS-Audio-Tokenizer-v2 ister. Kuantize yerel yol doğrulanmadı. |
| Fish Audio Drama 3 `9718202c34c2` https://huggingface.co/fishaudio/drama-3 | 41,50 GB | Yaklaşık 41 GB ve özel lisanslı; yalnız araştırma. Türkçe başarısı ve 8 GB uyumu bilinmiyor. |

## CUDA Toolkit kime gerekli

Yalnız **VoxCPM2 GGUF** için, o da ekran kartı sürümü derlenecekse. Kodda bunu isteyen tek satır plandaki `-DGGML_CUDA=ON` seçeneğidir.

| Motor | CUDA Toolkit | Neden |
|---|---|---|
| VoxCPM2 (kurulu), Chatterbox, Freya, MOSS-Nano PyTorch | Gerekmez | PyTorch kendi CUDA dosyalarını taşır (`cu134`, `cu126`) |
| MOSS-Nano ONNX | Gerekmez | İşlemcide çalışır |
| VoxCPM2 GGUF, ekran kartı | **Gerekir** | `voxcpm2-cli` bu bilgisayarda derlenir; `nvcc` yok |
| VoxCPM2 GGUF, işlemci | Gerekmez | `-DGGML_CUDA=ON` yazmadan derleyin, sonra `voxforge.models device voxcpm2-gguf-q8 cpu`. Hızı ölçülmedi |

Visual Studio 2026 C++ araçları ve CMake kurulu, PATH'te değil; derleme komutlarını **Developer PowerShell for VS** içinde çalıştırın. Hangi Toolkit sürümünün bu Visual Studio ile çalıştığı **denenmedi**; kurmadan önce NVIDIA'nın sürüm notundaki desteklenen derleyici tablosuna bakın: https://developer.nvidia.com/cuda-downloads. Ekran kartı sürücüsü 621.47. Bu turda hiçbir şey kurulmadı veya derlenmedi.

GGUF motoru her parçada programı yeniden açar. Bu yüzden ölçülen süre model yükünü de içerir ve kurulu VoxCPM2'nin RTF değeriyle doğrudan kıyaslanmaz.
