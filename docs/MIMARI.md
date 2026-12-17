# Mimari ve tasarım kararları

## Problem

İşlem izleme kuralları geniş tutulur, çünkü bir vakayı kaçırmanın maliyeti yüksektir. Bunun sonucu olarak alarmların büyük kısmı yanlış pozitiftir. Analist her alarmda aynı işleri yapar: müşteri profilini açar, geçmişe bakar, karşı tarafları inceler, isim taraması yapar ve bir gerekçe yazar. Tetkik bu toplama ve yazma işini bir ajana yaptırır. Kararı ise bilerek insana bırakır.

## Akış

1. **Alarm:** Deterministik kurallar (`rules.py`) alarmı üretir. Aynı kurallar hem ajanın `run_rule` aracında hem de politika kapısında kullanılır. Ajanın bir kurala bakmaması sonucu değiştirmez.
2. **Ajan döngüsü** (`agent/loop.py`): Planlayıcı hangi aracın çağrılacağına karar verir, döngü araçları çalıştırır ve sonucu geri verir. Planlayıcı bir LLM ya da deterministik bir baseline olabilir. Üçü de aynı araçları, doğrulayıcıyı ve denetim kaydını kullanır. Böylece karşılaştırma adil olur.
3. **Araçlar** (`tools.py`): Toplam yedi araç var ve hepsi salt okunur.
   - *En az yetki:* Bir çalışma yalnızca kendi alarmının müşterisini ve hesaplarını okuyabilir.
   - *Maskeleme:* Gerçek kişilerin adları (müşteri dahil) `MÜŞTERİ` ve `KİŞİ-003` gibi etiketlere çevrilir. Şirket ve kurum adları açık kalır, çünkü "SGK", "noter" ya da "işveren A.Ş." gibi bilgiler incelemenin bağlamıdır.
   - *Kanıt kaydı:* Ajana dönen her ID kaydedilir.
4. **Rapor** (`models.Report`): Öneri, tipoloji, güven düzeyi, bulgular, hafifletici unsurlar, Türkçe özet ve açık sorulardan oluşur. Her iddianın en az bir kanıt ID'si olmak zorundadır.
5. **Doğrulayıcı** (`validate.py`):
   - Uydurma ID varsa `unknown_evidence` hatası verir.
   - Ajanın hiç görmediği bir ID'ye atıf varsa `unseen_evidence` hatası verir.
   - Kanıtla tutmayan bir TL tutarı varsa `unsupported_amount` hatası verir.
   - Kapatma önerisinde hafifletici unsur, yönlendirme önerisinde bulgu olmasını şart koşar.
   - Hatalar ajana geri gönderilir. Ajanın en fazla 2 onarım hakkı vardır.
6. **Politika kapısı** (`policy.py`): Ajandan bağımsız sert bayraklara bakar.
   - Ülkesi eşleşen ya da neredeyse birebir aynı isimli bir yaptırım isabeti varsa veya yüksek riskli ülke işlemi varsa hızlı kapatma yapılamaz.
   - Doğrulamadan geçmeyen, güveni düşük olan ya da belge isteyen taslaklar öncelikli kuyruğa gider.
7. **İnsan kararı** (`app/console.py`): Analist taslağı kanıtıyla birlikte görür ve kararını gerekçesiyle kaydeder.
8. **Denetim kaydı** (`audit.py`): Ayarlar, veri parmak izi, prompt özeti, her model adımı, her araç sonucu, her taslak, yönlendirme, maskeyi açma ve insan kararı kaydedilir. Kayıtlar hash zinciriyle bağlıdır; bir satır değiştirilirse ya da silinirse zincir kırılır.

## Neden bu tasarım?

- **Ajan karar vermiyor, taslak hazırlıyor.** ŞİB kararı hukuki sorumluluk taşır. Ajanın değeri analistin zamanını kanıt toplamaktan karar vermeye kaydırmasıdır.
- **Sayılar deterministik kodda kalıyor.** Tutarları, eşikleri ve isim taramasını model hesaplamaz. Model okur, ilişkilendirir ve yazar. Kod da yazdıklarını kontrol eder.
- **Model kişisel veri görmüyor.** Tarama yerelde yapılır. Model yalnızca kayıt ID'sini, skoru ve ülke eşleşmesini görür. Etiket–isim eşlemesi banka tarafında kalır.
- **Baseline'lar aynı altyapıyı kullanıyor.** "LLM ne kattı?" sorusunun cevabı aynı araçlar, aynı doğrulayıcı ve aynı kapıyla ölçülür.

## Değerlendirme ölçütleriyle eşleşme

BDDK ile KKB'nin yapay zekâ sandbox'ı modelleri canlıya almadan önce güvenilirlik, açıklanabilirlik, şeffaflık ve mevzuata uyum açısından test etmeyi hedefliyor. Tetkik'te bu başlıkların karşılığı:

| Başlık | Tetkik'teki karşılığı |
|---|---|
| Güvenilirlik | Etiketli değerlendirme (`evaluate.py`), sabit veri tohumu, sıcaklık 0, araç ve onarım bütçesi, API hatasında alarmın insana düşmesi |
| Açıklanabilirlik | Her iddia kanıt ID'sine bağlı; hafifletici unsurlar ayrı listeleniyor; kural çıktısı ve politika gerekçesi raporda yer alıyor |
| Şeffaflık | Hash zincirli denetim kaydı, prompt ve araç şeması özetleri, veri parmak izi, maskeyi açma kaydı |
| Mevzuata uyum | Son karar insanda, en az yetki, kişisel veri maskeleme, yaptırım eşleşmelerinin ajandan bağımsız kapıyla tutulması |

Bu tablo projenin tasarım hedeflerini gösterir. Bir uyum belgesi değildir.
