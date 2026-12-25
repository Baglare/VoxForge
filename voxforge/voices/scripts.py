"""Short original reading texts for a reference recording (VF-032 D). Written for VoxForge."""

from __future__ import annotations

SCRIPTS: dict[str, list[dict[str, str]]] = {
    "tr": [
        {"id": "tr-notr-1", "style": "neutral", "title": "Liman defteri", "text": "Sabahın ilk ışıklarıyla birlikte liman yavaşça uyandı. Küçük tekneler sırayla iskeleden ayrılırken balıkçılar ağlarını kontrol etti. Ben de defterimi açtım ve o günün rüzgârını, bulutları ve denizin rengini not ettim."},
        {"id": "tr-notr-2", "style": "neutral", "title": "Ses dengesi", "text": "Çalışkan bir öğrenci, güzel düşünülmüş bir ödevi şüphesiz özenle bitirir. Jülide ile Hüseyin ise ağır çantalarını taşıyıp yağmurdan önce köprüyü geçti."},
        {"id": "tr-sakin-1", "style": "calm", "title": "Gece treni", "text": "Acele etmene gerek yok. Tren daha uzun süre bu istasyonda bekleyecek. Otur, sıcak bir çay iç; anlatacaklarını sessizce dinlerim."},
        {"id": "tr-gerilim-1", "style": "tension", "title": "Kapıdaki iz", "text": "Dur, kıpırdama. Kapının altında bir ışık var ve az önce orada değildi. Üçe kadar sayacağım; sonra hiç ses çıkarmadan geri çekileceğiz."},
        {"id": "tr-sevinc-1", "style": "joy", "title": "Dönen kuş", "text": "Bak, geri geldi! Kanadı tamamen iyileşmiş, inanabiliyor musun? Bütün kış onu bekledim ve işte şimdi yine pencerede şarkı söylüyor!"},
        {"id": "tr-ofke-1", "style": "anger", "title": "Verilen söz", "text": "Bana söz vermiştin! Herkes gittiğinde burada tek başıma bekledim. Şimdi gelip hiçbir şey olmamış gibi davranamazsın."},
    ],
    "en": [
        {"id": "en-neutral-1", "style": "neutral", "title": "Harbour notes", "text": "The harbour woke slowly with the first light of the morning. Small boats left the pier one by one while the crew checked their nets. I opened my notebook and wrote down the wind, the clouds and the colour of the sea."},
        {"id": "en-neutral-2", "style": "neutral", "title": "Sound balance", "text": "Three quick foxes judged the azure path by the old bridge. George thought the weather was too rough, but Beth chose the shorter road through the village anyway."},
        {"id": "en-calm-1", "style": "calm", "title": "Night train", "text": "There is no need to hurry. The train will wait at this station for a while. Sit down, have some warm tea, and tell me everything in your own time."},
        {"id": "en-tension-1", "style": "tension", "title": "Light under the door", "text": "Stop. Don't move. There is a light under that door, and it was not there a minute ago. I will count to three, and then we walk back without a sound."},
        {"id": "en-joy-1", "style": "joy", "title": "The bird came back", "text": "Look, she came back! Her wing has healed completely, can you believe it? I waited all winter, and now she is singing at the window again!"},
        {"id": "en-anger-1", "style": "anger", "title": "The promise", "text": "You gave me your word! Everyone else left and I waited here alone. You can't just walk in now and act as if nothing happened."},
    ],
}


def find(script_id: str) -> dict[str, str] | None:
    return next((item for items in SCRIPTS.values() for item in items if item["id"] == script_id), None)
