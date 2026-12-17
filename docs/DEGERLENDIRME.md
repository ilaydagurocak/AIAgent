# Değerlendirme

## Veri

`python -m tetkik generate` komutu varsayılan olarak 144 alarm üretir. Her alarm ayrı bir müşteriye aittir. Her müşterinin aylarca süren olağan hesap hareketi vardır (maaş, kira, fatura, kart harcaması ya da şirket akışları) ve son 30 günde bir senaryo eklenir. Alarmı gerçek kural üretir. Etiketler `labels.jsonl` dosyasında durur ve ajan bu dosyayı hiçbir zaman okumaz.

Her kuralın bir şüpheli senaryosu ve aynı kuralı tetikleyen masum bir ikizi vardır.

| Kural | Şüpheli | Masum ikiz | Tür |
|---|---|---|---|
| structuring | Düşük gelirli kişinin eşik altı nakitleri | Akaryakıt istasyonunun günlük hasılatı | sayısal |
| pass_through | Öğrenci hesabından aracı (mule) akışı | Müşteri ödemesinin ertesi gün maaş olarak dağıtılması | sayısal |
| fan_in | Çok sayıda kişiden toplanan küçük tutarlar ve ardından nakit çekim | Site yönetiminin her ay toplanan aidatları | sayısal |
| profile_mismatch | Açıklanamayan fonlar ve ardından altın alımı | Belgeli tapu satış bedeli | sayısal |
| high_risk_geo | Yeni şirketin yuvarlak tutarlı yurt dışı "danışmanlık" ödemeleri | Köklü ihracatçının faturalı alımları | sayısal |
| watchlist_hit | Ülkesi de eşleşen yaptırım isabeti | Benzer isimli yerli usta | sayısal |
| dormant | Hareketsiz hesaba tanımadık kişilerden para girişi | Yurt dışından dönen emeklinin kendi hesabından transferi | sayısal |
| structuring | Bakkalın her ay yatırdığı nakit, beyan edilen cironun 3 katı | Yeni açılmış akaryakıt istasyonu | bağlam |
| pass_through | Her ay faturayla gelip ortaklara akan para | Düğün için akrabalardan toplanan para | bağlam |
| fan_in | Her ay aynı kişilerden "KUPON/BAKİYE" girişi | Taşınma nedeniyle ikinci el eşya satışı | bağlam |
| high_risk_geo | Köklü mobilyacının son 4 ayda başlayan yuvarlak "consulting" ödemeleri | Yeni ithalatçının faturalı ve gümrüklü alımları | bağlam |
| watchlist_hit | Yaptırımlı ismin başka ülkeden birebir kullanımı | (sayısal ikiz yeterli) | bağlam |
| dormant | (sayısal şüpheli yeterli) | Veraset ilamıyla gelen miras payı | bağlam |

**Sayısal** senaryolarda geçmiş ve karşı taraf sayıları ikizleri ayırır. **Bağlam** senaryolarında sayılar bilerek ters yönü gösterir; ikizleri yalnızca açıklamalar ve profil uyumu ayırır. Sabit kontrol listesi (playbook) bu yüzden bağlam senaryolarının hepsinde yanılır. Bu set, bir ajanın kanıtı gerçekten okuyup okumadığını ölçmek için tasarlandı.

## Metrikler

| Metrik | Tanım | Neden önemli |
|---|---|---|
| Suspicious recall | Şüpheli alarmlardan kapatılması önerilmeyenlerin oranı | Bir vakayı kaçırmak en pahalı hatadır |
| Benign closed | Masum alarmlardan doğru şekilde kapatılması önerilenlerin oranı | Analistin kazandığı zaman |
| Missed after gate | Hızlı kapatma kuyruğuna düşen şüpheli alarm sayısı | Politika kapısından sonra kalan gerçek risk |
| Gate caught | Kapının durdurduğu yanlış kapatma önerileri | Kapının katkısı |
| Valid reports | Onarımdan sonra doğrulama hatası kalmayan raporlar | Uydurma kanıt ve tutar kontrolü |
| Human priority | Öncelikli kuyruğa giden alarmların oranı | İş yükü |
| Avg tool calls, token, maliyet | Çalışma başına ortalamalar | İşletim maliyeti |

`need_more_info` önerisi şüpheli alarmlarda "yakalandı" sayılır, masum alarmlarda ise "kapatılmadı" sayılır. Belge istemek güvenli bir seçenektir ama analistin zamanını alır.

## Sonraki adımlar

1. LLM sütununu doldur: önce `--limit 12` ile dene, sonra 144 alarmın hepsinde çalıştır. Maliyeti de kaydet.
2. Hata analizi yap: LLM'in yanıldığı alarmları `results.jsonl` dosyasından çıkar ve senaryo bazında hata türlerini yaz (yanlış kapatma, gereksiz belge isteme, onarılamayan doğrulama hatası).
3. Prompt ve araç ablasyonu yap: `counterparty_summary` aracı ya da hafifletici unsur kuralı olmadan sonuçlar nasıl değişiyor?
4. AMLworld'ün küçük bir alt kümesinde dış geçerlilik kontrolü yap.
