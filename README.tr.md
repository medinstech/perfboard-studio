<p align="center">
  <a href="https://medinstech.com"><img alt="Medinstech · Perfboard Studio: delikli plaket üzerinde devre tasarımı ve lehimleme rehberi. Bir NE555 astable şemadan kurulum rehberine gidiyor: şema çizilir, parçalar yerleştirilip kablolanır, kart çalıştırılır (bakır gerilimine göre renklenir, LED yanıp söner, osiloskop izi çizer) ve rehberin adımları lehimleme sırasıyla işaretlenir." src="./docs/images/banner.tr.svg"></a>
</p>

<p align="center">
  <b>Devreyi çizin, ekranda deneyin, adım adım rehberle lehimleyin.</b><br>
  Delikli plaket, şeritli kart ve breadboard için ücretsiz masaüstü uygulaması.
</p>

<p align="center">
  <a href="https://github.com/medinstech/perfboard-studio/actions/workflows/ci.yml"><img alt="testler" src="https://img.shields.io/github/actions/workflow/status/medinstech/perfboard-studio/ci.yml?branch=main&style=flat-square&label=tests"></a>
  <a href="https://github.com/medinstech/perfboard-studio/releases/latest"><img alt="son sürüm" src="https://img.shields.io/github/v/release/medinstech/perfboard-studio?style=flat-square&color=0d00ff&label=release"></a>
  <a href="./pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-0d00ff?style=flat-square"></a>
  <a href="./LICENSE"><img alt="Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-0d00ff?style=flat-square"></a>
</p>

![Pencere, çizilmiş bir NE555 devresinden montaj rehberine: sağ üstteki düğme bir kart seçtiriyor, parçaları yerleştiriyor, kabloluyor ve rehberi açıyor](./docs/images/workflow.tr.gif)

<p align="center">
  Çizilmiş ama henüz kurulmamış 555 flaşör örneği, sağ üstteki düğmeyle<br>
  montaj rehberine kadar: devrenin denendiği hazır kart boylarından biri seçiliyor,<br>
  parçalar yerleşiyor, bağlantılar kablolanıp denetleniyor.
</p>

<p align="center">
  <b>1.</b> Windows, macOS ya da Linux için kurulum dosyasını <a href="https://github.com/medinstech/perfboard-studio/releases/latest"><b>indirin</b></a> — ya da <a href="#çalıştırmak"><code>uv tool install perfboard-studio</code></a><br>
  <b>2.</b> Ana sayfada ilk devrenizi çizin, bir örnek açın ya da 1 dakikalık turu başlatın<br>
  <b>3.</b> Montaj rehberi açılana kadar sağ üstteki mavi düğmeye basın — sıradakinin adını hep o söyler
</p>

<p align="center">
  <a href="./docs/MCP.md">MCP sunucusu</a>
  &nbsp;·&nbsp; <a href="#ya-da-hazır-bir-kart-açın">Örnek kartlar</a>
  &nbsp;·&nbsp; <a href="./CHANGELOG.md">Changelog</a>
  &nbsp;·&nbsp; <a href="./README.md">English</a>
  &nbsp;·&nbsp; <a href="./README.zh-CN.md">中文</a>
</p>

Yeni misiniz? [İlk kartınız: Ana Sayfa'dan montaj rehberine](./docs/FIRST_BOARD.md)
555 flaşörü yukarıdaki adımların hepsinden yaklaşık on dakikada geçirir (yalnızca İngilizce).

Perfboard Studio elle lehimlenen kartlar için yapıldı ve bundan üç şey çıkıyor. Lehim izi
ile tel ayrı bağlantılardır, maliyetleri ve sınırları farklıdır, hangisinin kullanılacağını
router seçer. Montaj rehberi, lehimleme sırasına göre, ölçülecek kontrol noktalarıyla
bir adımlar dizisidir. Kart da devreye karşı denetlenir: gerçekte neyin bağlı olduğu
çıkarılır, perfboard için bu sizin döşediğiniz bakırdır.

---

- **Doğrulama adımları olan bir lehimleme rehberi.** Sadece "R1'i buraya lehimle"
  değil; *"blok 2 bitti → U1 pin 4 ile C3(−) arasında süreklilik olmalı"* ve *"güç
  vermeden önce: GND ile V+ arası 10 kΩ üzerinde okumalı"*. Netlist'ten
  türetildiği için genel tavsiye değil, o karta özel.
- **Önce devre, sonra kart denetlenir.** Devre daha çizilirken ERC, besleme pini
  hiçbir yere bağlanmamış bir entegreyi, ters çizilmiş bir elektrolitiği ya da LED'i,
  tek bir pine ulaşan bir neti ve hiçbir konnektörün ya da pilin karta getirmediği bir
  beslemeyi yakalar. Devre karta geçince perfboard için LVS kartın
  gerçek bağlantısallığını çıkarır ve şemayla karşılaştırır: açık devreler, kısa
  devreler ve boşta kalan iletkenler havyayı elinize almadan önce raporlanır.
- **Lehimlemeden önce çalıştırın.** Kart kablolandığı gibi çalışır: LED'ler yanar, bakır
  gerilimine göre renklenir ve Arduino programınız karttaki ATmega328P'de koşar. Bu bir
  modeldir, [gerçek bir kartla henüz karşılaştırılmadı](#lehimlemeden-önce-çalıştırın).
- **Tek tip değil, altı tip bağlantı.** Bacak bükme, lehim yolu, telli lehim yolu,
  çıplak tel, izoleli tel ve üstten jumper — altısının da maliyeti, sınırı ve
  bozulma biçimi farklı, ve router altısını da fiyatlandırıyor. Gerçekten
  lehimlenmesi keyifli bir yerleşimi çıkaran şey bu.
- **Önce breadboard, sonra plaket.** Lehimsiz breadboard da bir kart tipi: yerleştirilir,
  jumper'larla ve raylardan gelen güçle kablolanır, içinde havya olmayan bir kurulum
  rehberi alır. Devre çalışınca aynı tasarım plakete geçer — ya da delik delik
  lehimlenebilir bir breadboard'a.
- **Yalnızca üçüncü boyutun görebildiği dört kural.** Kutuya sığmayan bir parça,
  üstüne parça lehimlenecek bir jumper, sıcak bir parçanın fazla yakınında duran
  ısıya duyarlı bir parça, ve bir modülün yükseltilmiş kartının altına sığan ama modül
  takılınca kimsenin ulaşamayacağı bir parça. 3D görünüm bir resim değil, kontrol aracı — ve kart,
  aynı gövdelerden oluşan bir STEP modeli olarak da çıkar, kutusu etrafına çizilsin diye.
- **Gerçek parçalar, adlarıyla.** Katalogdan bir BC547, 7805 ya da Arduino Nano seçin;
  veri sayfasının her bacağa verdiği adla gelir. Elinizde bir KiCad netlist'i varsa o da
  aynı yoldan girer — sembolü pinleri elinizdeki parçadan farklı numaralıyorsa pinler
  adlarıyla yeniden numaralanır, kart gerçekten lehimleyeceğiniz parçaya göre kablolanır.
- **Pin haritası ve başlangıç kodu.** Üzerinde mikrodenetleyici olan bir kartta *Dosya ▸ Dışa
  Aktar ▸ Donanım Yazılımı ve Pin Haritası…* netlisti pinlerinden izler ve `pins.h`, bir
  Arduino `.ino` duman testi ile MicroPython `pins.py` yazar.
- **Ajan-dostu.** MCP sunucusu, headless CLI ve git ile diff alınabilen proje
  dosyası; hepsi GUI ile aynı komut veri yolunu kullanır — yani bir insanın ve
  bir modelin aynı oturumda birlikte çalıştığı bir kartta geri alma çalışır.

> **Durum: pre-alpha, ve uçtan uca çalışıyor.** Devre giriyor, lehimleme
> rehberi çıkıyor. Eksik olan tek şey dogfood testi — henüz kimse üretilen bir
> rehberi takip ederek gerçek bir kart lehimlemedi ve proje planına göre bu
> olmadan M5 kapanmıyor. Gerisi çalışıyor; her sürüm üç masaüstü
> platformunun her biri için bir kurulum paketi yayınlıyor; Windows'unki 0.26.0'dan
> itibaren kod imzalı.

**Şuraya atla** — [Çalıştırmak](#çalıştırmak) ·
[Bağlantılar](#her-bağlantı-aynı-şey-değildir) · [İki yüz](#her-iki-yüz-ve-üçüncü-boyut) ·
[Gerçek parçalar](#gerçek-parçalar-adlarıyla) · [Şema](#önce-devreyi-çizin) ·
[Simülasyon](#lehimlemeden-önce-çalıştırın) ·
[Rehber](#rehberin-bir-sırası-var-ve-onu-izleyebilirsiniz) ·
[Bir ajandan](#bir-ajandan) · [Nasıl kurulmuş](#nasıl-kurulmuş) ·
[Belgeler](#geri-kalan-her-şeyin-yazılı-olduğu-yer) · [Katkı](#katkı)

## Her bağlantı aynı şey değildir

Çoğu araç perfboard bağlantısını "bir tel" olarak modeller. Oysa perfboard'da iki noktayı
birleştirmenin, her birinin kendi maliyeti, sınırı ve arıza biçimi olan **altı** fiziksel
yolu vardır — ve router'ın gerçekten lehimlemesi keyifli bir yerleşim üretebilmesinin
sebebi tam olarak bu farkı modellemesidir:

| | nedir | notlar |
|---|---|---|
| bacak bükümü | parça bacağının yakın bir deliğe bükülmesi | pratikte bedava, 3–4 delik |
| **lehim yolu** | komşu pedlerin yalnızca lehimle birleştirilmesi | sadece dik (ortogonal); yan pede ~0,6 mm |
| **telli lehim yolu** | aynısı, kalaylı bir telin üzerinde | ~10× daha düşük direnç, uzunluk sınırı yok |
| çıplak tel | lehim yüzeyinde kalaylı tel | başka bir çıplak iletkenle kesişemez |
| izoleli tel | serbestçe kesişebilir | hazırlık süresi maliyeti var |
| parçaların üstünden jumper | parça yüzündeki izoleli jumper | görünür, gövde alanı işgal eder |

Komşu pede olan 0,6 mm'lik boşluk, lehim yollarını hem bu kadar kullanışlı hem de bu
kadar kolay yanlış yapılır kılan şeydir. Perfboard Studio bu riski router'ın maliyet
fonksiyonuna işler ve işaretlenen her noktayı montaj rehberinde bir ölçüm adımına
dönüştürür.

**Ya da hiç lehimsiz.** Lehimsiz breadboard da bir kart tipi; satıldığı üç boyutta, ve
delikleri tahtanın bastığı gibi adlandırılır — `e12`, önce sıra harfi. Yerleştirici iki
neti aynı klibe koymaz ve her entegreyi oluğun üstüne oturtur, router jumper'ları boş
deliklere, toprağı ve gücü raylara taşır, rehber de bir kurulum rehberine dönüşür: önce
plastiğin üstüne düz yatan jumper'lar, hiçbir yerde havya yok. Devre çalışınca *Dosya ▸ Bu
Tasarımdan Yeni Kart Oluştur…* onu plakete taşır; breadboard'un dosyası olduğu gibi kalır.
Ya da *Dosya ▸ Aynı Yerleşimle Lehimlenebilir Breadboard'a…* onu lehimlenebilir bir karta
koyar — aynı delikler ve şeritler, bakırda — her parça ve jumper eski deliklerinde; onunla
gelen rehber de yeniden bir lehimleme rehberidir.

![Yarım boy breadboard'a yerleştirilip kablolanmış NE555 astable](./docs/images/breadboard-3d.png)

<a id="iki-yuz"></a>

## Her iki yüz, ve üçüncü boyut

![NE555 astable devresi yerleştirilmiş ve kablolanmış hâliyle 2D editör](./docs/images/editor-component-side.png)

<p align="center">
  İddianın tamamı durum çubuğunda: sorun yok, kart yedi netinin yedisinde de devreyle<br>
  uyuşuyor — bir de tezgâhta kontrol edilecek bir yer: yalıtımı ölçülecek bir ped, montaj<br>
  rehberinin multimetreyle yapılacak bir kontrole çevirdiği.
</p>

Bakır lehim yüzeyindedir; bu yüzden lehim yüzeyi bir "ayna modu" değil, tam yetkili bir
görünümdür — ve **bakmadığınız** yüzdeki bakır taralı çizilir, çünkü kart saydam değildir
ve dolu çizilen bir iletken *bu senin önünde* der.

**Ve bakır her iki yüze de gider.** Her iki yüzünde de ped olan bir kartta çizdiğiniz,
baktığınız yüze gider; bir nete de kendi yüzü verilebilir — Özellikler'de **Fark Etmez**,
**Parça Yüzü** ya da **Lehim Yüzü** — ve otomatik kablolama onu elinden geldiğince o yüzde
tutar. Bir iz yüz değiştirmeyi kendi netinin bir pininden ya da rehberin önce doldurtup sonra
ölçtürdüğü boş bir delikten yapar; oturmuş bir parçanın o yüzde örttüğü bir pine giden tel
yanındaki boş delikte biter ve alttaki kısa bir bacak artığı o deliği pine bağlar. Bir net kendi yüzünde kalamadığında otomatik
kablolama hangi bağlantıların oradan ayrıldığını ve nedenini söyler.

![Lehim yüzeyi; karşı yüzdeki bakır taralı](./docs/images/editor-solder-side.png)

3D görünüm bir resim değil, bir kontrol aracıdır. Yukarıdan bakışın hiçbir şekilde
göremeyeceği dört kural vardır: kutuya sığmayacak kadar yüksek bir parça, üzerine
lehimlenecek bir gövdenin altında sıkışan bir jumper, sıcak bir parçaya fazla yakın duran
ısıya duyarlı bir parça, ve bir modülün yükseltilmiş kartının altındaki bir parça —
yukarıdan bakınca çakışma gibi görünür; sığar, ama modül takılınca ona ulaşılamaz.

![Aynı kart 3D'de](./docs/images/board-3d.png)

**Kartın yanında durur, ve tıklamaya cevap verir.** Kart, şema, 3D ve montaj rehberi tek bir
kanvasın üstünde sekmelerdir; yana sürüklenen bir sekme ötekilerin yanında durur. 3D'de
tıklanan bir parça kartta ve şemada seçilir, montaj rehberi de onun adımına gider; orada
tıklanan bir tel netini her yerde vurgular; ve nerede seçilmiş olursa olsun seçili olan 3D'de
renklenir — üç görünüm tek bir seçimi gösterir. **2D + 3D Bölünmüş** (`Ctrl+Shift+3`) ikisini tek tıkla yan yana koyar.

**Ve STEP olarak çıkar.** *Dosya ▸ Dışa Aktar ▸ 3D Model (STEP)…* kartı, bir mekanik CAD
programının ölçebileceği ve etrafına kutu kesebileceği katılar olarak yazar: bütün delikleri
ve montaj delikleri içinden geçen kartın kendisi, her parça kapladığı yer olarak — DRC'nin
taşma ve fazla-yükseklik kurallarının ölçtüğü dış hat ve yüksekliğin ta kendisi —, deliğinden
aşağı inen her bacak, ve kesim listesinin yazdığı kalınlıkta, kesiştiği her şeyin üstünden
geçen her tel. Dosyayı uygulama kendisi yazar; ne grafik sürücüsü ne ek bir bağımlılık
gerekir, ve bir proje kaydı onu diğer çıktıların yanına koyar.

## Gerçek parçalar, adlarıyla

![Arduino Nano röle sürücü: katalogdan parçalar, pin başlıklarındaki Nano, kartta pin adları ve etiketler](./docs/images/catalog-and-pin-names.png)

Bir kılıf bir parça değildir. Bir TO-92 bir BC547 de olabilir, bir 2N7000 ya da bir 78L05
de; kartın dayandığı bilgi hangi bacağın beyz olduğudur. Kütüphane, delikli bir
kartın gerçekten yapıldığı parçaların **kataloğuyla** başlar — transistörler ve MOSFET'ler,
regülatörler ve gücün karta giriş yolları, diyotlar, sensörler ve ekranlar, entegreler,
anahtarlar, röleler, buzzer'lar ve geliştirme kartları — ve birini seçmek onu değeri, veri
sayfasının her bacağa verdiği ad ve çizildiği sembolle yerleştirir; her birinin hangi veri
sayfasından geldiği de yazılıdır. Kartta duran bir parça, Özellikler panelinde kılıfının
yanındaki **Değiştir…** ile başka bir parça olur: aynı yerde, aynı referans ve aynı netlerle, tek bir
geri alma adımında.

**Bu adlar pinlerin yanına basılır**, kartta ve 3D'de; bir klemens ya da bir geliştirme
kartı onlara bakılarak kablolanır. Bütün kart için bir kerede yerleşirler: bir ad önüne
çıkan ilk engelde durur, tek sıralı bir parça adlarını boş olan yanına basar, yeri biraz
dar olan ad daraltılır, hiç yeri olmayan basılmaz ve parçanın araç ipucunda listelenir. Bir
geliştirme kartı bir **modüldür** — pin başlıklarının üstünde duran kendi kartı — ve iki
görünümde de üzerinde ne varsa o olarak çizilir, üreticilerin çizimlerinden ve KiCad'in
modellerinden ölçülerek: bir Nano'nun köşesi üstüne dönmüş çipi, USB soketi ve reset butonu;
bir ESP32 geliştirme kartının radyo kalkanı ve anteni; yeşil bir Pico. Hangi yönde
takılacağı resimden belli olur. Ve **kartın üstüne yazılabilir**: onu alan klemensin yanına
"12V IN" gibi bir etiket iki yüzden birine konur, 1:1 çıktıda ve rehberde basılır.

![Aynı kart 3D'de: üzerinde ne varsa o olarak çizilmiş, başlıklarının üstünde duran Nano, pinlerin yanındaki adlar](./docs/images/module-3d.png)

**Bir KiCad netlist'i tahminlerle değil parçalarla gelir.** Yukarıdaki kart,
[`examples/nano-relay.net`](./examples/nano-relay.net) dosyasının olduğu gibi içe
aktarılmış hâlidir. Değerleri katalog parçalarını adlandırır — Nano, BC547, 1N4007, 7805 —
KiCad footprint adları da gerisini ölçer, `R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm`'den
`SW_PUSH_6mm`'e. Şemadaki sembol pinleri parçadan farklı numaralıyorsa pinler adlarıyla
yeniden numaralanır: KiCad bir Nano'yu bir yandan aşağı öbür yandan yukarı, LED'ini katot
önce, üzerine "BC547" yazılmış genel bir transistör sembolünü de emetör önce numaralar —
numarasıyla alındığında her biri kartı var olmayan bir parçaya göre kablolardı.

**Paneldeki parça yerleştirilmez, tellenir.** Kutunun içinde duran bir pot, jak ya da
footswitch sağ tık menüsünden panele alınır: kartta tellerinin geldiği bir sıra pede
dönüşür, pinlerinin olduğu yerde, böylece bakır yollar onlara ulaşmaya devam eder; şemada ve
parça listesinde ise yine bir pottur. Rehber onu uzun tellerle birlikte bağlatır, hangi pedin
hangi uca gittiğini ve tellerin hangi kenardan çıktığını söyler, her teli kendi netinin
renginde kesim listesine koyar ve netlerini ancak telleri takıldıktan sonra kontrol eder.

## Önce devreyi çizin

Kart neyin nereye gideceğini söyler. Kartın yanındaki sekmede duran şema paneli (`Ctrl+2`) *ne inşa
ettiğinizi* söyler — ve onu söylediğiniz yer de burasıdır: **Parça Ekle…**, iki pini
**Bağla**, **Karta Yerleştir**. Önce devre, sonra yerleşim; diğer her EDA aracının
çalıştığı sıra ve bu aracın şimdiye kadar yapamadığı şey.

![Şema panelinde NE555 astable](./docs/images/schematic.png)

**Sayfa, siz devralana kadar sizin için yerleşir.** Üzerinde hiçbir şey taşınmadıkça
netlist'ten çizilir, yani senkron tutulacak bir şey yoktur; bir sembolü taşıyın, döndürün ya
da bir tel çekin, o andan itibaren sayfa sizindir — **Düzenle** onu yerleşime geri verene
kadar; her bağlantı yerinde kalır ve tek adımda geri alınır. Tel pinden pine ya da çizilmiş
bir telin üstüne gider — bir **T**, düştüğü yerde bir noktayla — ve tıkladığınız her yerde
döner. Çizildikten sonra sürüklenerek yeniden biçimlenir ya da ucu başka bir pine taşınır;
Delete onu keser ve hangi pinlerin netten ayrıldığını söyler. Çizilemeyecek kadar kalabalık
bir net de pindeki ya da teldeki bir etiketle adına göre bağlanır. Toprak ve besleme ray simgesine dönüşür, tel olarak çizilmez: okunabilir bir sayfa
ile her şeyin üzerinden geçen on bir çizgi arasındaki fark budur. Polarite parça
kütüphanesinin kendi pin ADLARINDAN okunur; böylece bir LED'in katodu da bir diyotun katodu
da çizgili uca gelir — bunlar karşıt pinlerdir ve pin 1'e bakarak tahmin eden bir kural
ikisinden birini ters çizerdi. Kütüphanenin pin düzenini bilmediği bir parça — örneğin
TO-92 — etiketli bir kutu olarak çizilir: oraya bir transistör sembolü koymak, hangi bacağın
beyz olduğunu iddia etmek olurdu.

Ayrıca çapraz izleme yapar: bir sembole tıklayın, o parça kart üzerinde seçilsin; bir hatta
tıklayın, ait olduğu net iki yerde birden vurgulansın. LVS'in *VOUT neti açık* demesi,
VOUT'a bakabildiğinizde çok daha işe yarar.

**Ve pencereden çıkar.** *Dosya ▸ Dışa Aktar ▸ Şema…* sayfayı belgenin yanına üç biçimde
yazar: gömmek ya da düzenlemek için SVG, basıp kartın yanında tutmak için PDF, devrenin
neden çalışmadığını sorduğunuz mesaja yapıştırmak için PNG. Üçü de aynı SVG'den üretilir,
dolayısıyla devre konusunda birbirleriyle çelişemezler — ve dışa aktarılan sayfa panelin
koyu zemini yerine beyaz üzerine siyahtır: hangi hattın kaynak hangisinin toprak olduğunu
zaten ray simgeleri söylüyor, fotokopi ise rengi değil biçimi taşıyor.

## Lehimlemeden önce çalıştırın

*Devre ▸ Simülasyon…* (`F9`) ya da kartın ve şemanın üstündeki simülasyon düğmesi, devreye ayrı
bir pencerede güç verir. **Kart, kablolandığı gibi** döşediğiniz bakırı çalıştırır; eksik tel açık
devre, köprü kısa devre olur. **Devre, çizildiği gibi** şemayı çalıştırır. Kart resminde LED'ler
akımlarına göre parlar, butonlara ve anahtarlara basılır; DC motor, küçük servo, L293D, LM386, 4051,
4066, HC-SR04 mesafe sensörü, LM35 gibi sıcaklık sensörleri, yedi parçalı göstergeler, LCD 1602,
SSD1306 OLED ve DHT11, DHT22, DS18B20 sensörleri, döner enkoderler, 4 x 4 tuş takımı, WS2812B
şeritler ve bir dizi I2C modülü modellidir. Bir deliğe tıklayıp gerilimini okursunuz, osiloskopa
iki imleç koyar ve izleri CSV olarak kaydedersiniz. Fazla akım ya da ısı, ters bağlı kondansatör
ya da besleme, koruma diyodu olmayan röle ve kısa devre gibi durumlarda uyarır.

Bu penceredeki kart canlıdır: bakır gerilimine göre renklenir, noktalar akımın yönünde ilerler ve
bir parçanın üstüne gelince gerilimi, akımı ve gücü okunur.

**Pedalı lehimlemeden dinleyin.** Bir giriş, bir de çıkış ses jakı varsa *Devreden Geçirip Çal*,
programın ürettiği bir gitar cümlesini simüle edilen devreden geçirir ve çıkanı çalar. Duyduğunuz
modelin sesidir, lehimlenmiş bir pedalın değil.

**Kartın ne kadar güç istediğini söyler.** *Devre ▸ Güç Bütçesi…* her parçanın şu an ve her şey
açıkken ne kadar akım çektiğini toplar: pil ne kadar dayanır, nasıl bir adaptör gerekir, hangi
regülatör fazla ısınır. Entegreler ve modüller veri sayfalarına göre sayılır; akımı bilinmeyen
parça bilinmiyor diye yazılır.

**Programınızı çalıştırır.** ATmega328P — Nano, Pro Mini, çıplak DIP-28 ya da shield'in
altındaki Uno — `.hex` dosyasını doğrudan, `.ino` dosyasını ise derlemek için Arduino IDE
kuruluysa alır; seri port penceresi vardır ve seri hatları bağlı iki kart birbiriyle haberleşir.
ATtiny85 de program çalıştırır (seri portu yoktur). Henüz programınız yoksa *Tüm Parçaları
Dene*, 16 MHz'lik bir ATmega328P'de hazır bir program çalıştırır: parçaları dener ve her birinin
ne yanıt verdiğini seri port penceresine yazar. Bunun uymadığı yerde *Yakıp Söndür*, bir şey
açan pinleri yakıp söndürür. Programınız dosyaya kaydedilmez: `.perf` dosyasının yanında duran,
kartla aynı adlı `.hex` kendiliğinden yüklenir, başkasını her seferinde yeniden yüklersiniz.

Yapmadıkları:

- ESP32, ESP8266, RP2040, Nano Every ve diğer çipler **benzetilmez**, onlar için yazdığınız
  program çalışmaz; pinlerini elle ayarlarsınız. Yalnızca hazır programlar ESP32 ya da Pico
  kartında, çipin yerine geçen bir ATmega328P ile çalışır: hız, Wi-Fi ve Bluetooth gösterilmez.
- I2C'de yalnızca modellediği modüller cevap verir. Trafik osiloskopta görünmez: programın kimi
  çağırdığını ve ona ne söylediğini ayrı bir sekme listeler. SPI yalnızca master'dır. Analog karşılaştırıcı, pinden saatlenen zamanlayıcı, zamanlayıcıyla başlatılan ADC
  ve flash'a yazma yoktur. Program bunlardan birini kullanınca pencere uyarır.
- Ölçüldüğü tek bilgisayarda bir Arduino örneği, karta ve bilgisayarda o sırada çalışan diğer
  işlere göre gerçek zamanın yaklaşık yarısı ile dörtte üçü arasında bir hızda, PWM'li
  motor ise çok daha yavaş çalışır; pencere hızı yazar.
- Modeller tipik parçalardır; kart parazitleri ve lojik gecikmesi yoktur. Tolerans sekmesi devreyi
  her direnç ve kondansatör toleransı kadar şaşmışken yeniden çalıştırır; entegre ve
  transistörler orada da tipik kalır, içinde program olan devre denenmez. Modeli olmayan
  parça nedeniyle listelenir ve dokunduğu netler "?" gösterir. Motor tek bir küçük 3 V motordur,
  servo akımı varsayımdır.
- Çözücünün hesabı on iki devrede ngspice ile denetlendi. Bu bir ölçüm değildir: **buradaki
  hiçbir şey gerçek bir kartla karşılaştırılmadı.**

SPICE netlist dışa aktarımı (`.cir`) ayrıdır, bu simülatörle bağı yoktur.

![Simülatör bir Uno shield'inde Arduino programı çalıştırıyor: üç LED'den biri yanıyor, pinler osiloskopta, altında seri port](./docs/images/simulation.png)

## Rehberin bir sırası var, ve onu izleyebilirsiniz

![NE555 kartı kendini kuruyor: önce parçalar, sonra kart çevriliyor ve bakır işleniyor](./docs/images/assembly.gif)

Parçalar **en kısadan başlayarak** takılır — erken takılan yüksek bir parça, kısa olanlar
lehimlenirken kartın tezgâha düz yatmasını engeller. Sonra kart ters çevrilir ve bakır
işlenir; entegreler ısı ile ESD nedeniyle en sona kalır. Bir parçanın gövdesi altında
sıkışıp kalacak bir jumper **ilk** faza alınır, çünkü o parça yerine lehimlendiğinde artık
çok geçtir.

Animasyon kartı ortada ters çeviriyor, çünkü siz de öyle yaparsınız: perfboard saydam
değildir ve bu montajın yirmi iki adımının on dördü yukarıdan göremediğiniz yüzde
gerçekleşir. Animasyon, 3D panelindeki montaj kaydırıcısının çağırdığı fonksiyonun aynısı
oynatılarak üretiliyor — yani rehberin gerçekten vermediği bir sırayı gösteremez.

Her tel adımı telin kendisini iki kez çizer: kartın delikleri üzerinde büküleceği şekliyle,
bir de düz hâliyle, her işareti bir uçtan ölçülmüş olarak. Rehber hepsini gerçek boyutta,
50 mm'lik bir cetvelin yanında vererek biter — %100 ölçekte yazdırın, her teli çizimine göre
kesin, işaretleyin, bükün. Bir çizimin uçtan uca boyu kesim listesinin verdiği uzunluğun ta
kendisidir, çünkü ikisi de aynı sayılardan gelir.

![Kart, 3D ve montaj rehberi yan yana: on adım işaretlenmiş, sıradaki — 7805 — üçünde de vurgulanmış](./docs/images/guide-and-3d.png)

**Ve tezgâhta kaldığınız yeri tutar.** Montaj Rehberi paneli (`Ctrl+4`) adımları teker
teker, tezgâhın öbür ucundan okunacak büyüklükte gösterir: kartın o adımdaki hâli, adımın
deliklerine yakınlaştırılmış ve parçası vurgulanmış — lehim yüzeyinde yapılan bir adım için
lehim yüzeyinden —, ardından rehberin kendi sözleriyle adım, parçanın hangi yönde takılacağı,
delikleri ve aşamanın işaretlenecek ölçümleri. **Yapıldı, sıradaki** adımı işaretleyip
ilerler, **Geri** geri döner. İşaretler o kartta kalır — dosyada değil uygulamanın
ayarlarında tutulur, yani işaretlemek bir düzenleme sayılmaz ve geri alma geçmişine girmez —
ve montajın tamamı bir tık ötede, **Genel bakış** içindedir; orada **Sıradaki Adım**
işaretsiz ilk adımı bulur. Adım kartta ve 3D'de de vurgulanır, 3D görünüm de kartı montajın
o anındaki hâliyle gösterir; altındaki **Oynat**'ın iki yanındaki oklar birer adım ilerler —
elinde havya olan birinin montajda ilerlemek istediği yol da budur.

## Birden çok kart ve bir kablo

Bir proje birden çok kart olabilir: örneğin bir denetleyici ve besleme kartı, aralarında bir
kablo. **Kart ▸ Kart Ekle** (ya da kartın üstündeki şeritte **+ Kart Ekle**) ikinci bir kart
ekler ve öne getirir; şerit bundan sonra her kartı adıyla gösterir, ilk girişi **Sistem** ise
kartları yan yana, aralarındaki kabloları tellerinin renkleriyle çizer. Devre yine bir kez
çizilir, her parça ait olduğu karta yerleştirilir. İki kartı bağlamak için **Kart ▸ Kablo
Ekle…** her karttan bir konnektör ister ve telleri net'e göre eşler; eşleyemediğini tahmin
etmek yerine söyler. Denetimler bütün sistem boyunca çalışır; kartlar arasında kopuk bir net
ya da ters bağlanmış bir kablo kablonun adıyla bildirilir. Her kartın montaj rehberi
kablolarla biter: neyin kesileceği, her ucun nereye gittiği ve neyin ölçüleceği.

![Sistem: iki kart ve aralarındaki kablo, kablo seçili, telleri Özellikler'de listeli](./docs/images/system/2-system.png)

Anlatım [İlk kartınız](./docs/FIRST_BOARD.md#several-boards-and-a-cable) sayfasında
(yalnızca İngilizce) ve `examples/relay-and-supply.perf` açılabilecek bitmiş bir sistem.

## Çalıştırmak

Bu bir masaüstü uygulaması, yani onu edinmenin olağan yolu bir kurulum paketi kurmak.
Python gerekmiyor.

**[⬇ Son sürümü indirin](https://github.com/medinstech/perfboard-studio/releases/latest)**

| | |
|---|---|
| **Windows** | `.exe` kurulum paketi |
| **macOS** | `.dmg`, Apple silicon |
| **Linux** | `.AppImage`, x86_64 |

Üçü de kendilerini üreten etiket tarafından derlenip smoke-test ediliyor. **0.26.0'dan
itibaren Windows kurulum paketi Medinstech tarafından kod imzalı**; bir güncelleme de
kendini yalnızca imzalı bir paketten kuruyor. macOS ve Linux paketleri henüz imzalı değil,
o yüzden ilk açılışta uyarı veriyorlar ve release notları uyarının nasıl geçileceğini
yazıyor. Bkz. [docs/RELEASING.md](./docs/RELEASING.md).

Arayüz **İngilizce, Türkçe ve Basitleştirilmiş Çince** konuşur (`--lang tr`, `--lang zh`, ya
da sistem diline göre otomatik); yazdığı montaj rehberi de öyle — adımlar, kontroller, kesim
listesi.

### PyPI'dan

Paketi olmayan iki platform için — Intel Mac, ARM üzerinde Linux — ve imza uyarısını
geçmek istemeyenler için. **Python 3.12+** gerekir:

```sh
uv tool install perfboard-studio    # ya da: pipx install perfboard-studio

perfboard-studio                    # boş bir kartla başlat
perfboard-studio bir/kart.perf      # ...ya da bir doküman aç
perfboard-studio --version
```

**Düz `pip install` değil, `uv tool` ya da `pipx`** — çünkü bu bir kütüphane değil,
uygulama. İkisi de onu kendine ait bir ortama kurar ve `perfboard-studio`'yu PATH'e koyar;
`pip install` ise ya 400 MB'lık Qt ve VTK'yı ortak bir `site-packages` içine yığar ya da
Debian, Ubuntu ve Fedora'da sistem Python'ı tarafından doğrudan reddedilir (PEP 668).
Klondan kurmak için bir virtualenv içinde `pip install -e .`.

O 400 MB'ın çoğu Qt ve VTK. Daha küçük bir sürüm yok, çünkü 3D görünüm isteğe bağlı bir
ek değil, uygulamanın dayandığı bir kontrol aracı.

### Sıfırdan bir kart

Pencerenin başlığı bu yolu adım adım yürür — **Devre, Kart, Yerleşim,
Kablolama, Kontrol, Montaj** —, kartın her adımda nerede durduğunu söyler ve sağındaki
düğme sıradaki adımı yapar. Elle yapıldığında akış şöyle:

Şemayı açın (`Ctrl+2`) ve devreyi çizin: parçaları Kütüphaneden sayfaya
sürükleyin ya da art arda ekleyin: **Parça Ekle…**, parçanın ne olduğunu yazın, Enter;
istediğiniz yere taşıyıp döndürün, **Bağla** ile pinden pine ya da çizilmiş bir telin
üstüne tel çekin (iki ucuna ve aradaki her dönüşe tıklayarak ya da sürükleyerek; bir besleme pininde birleşen
net o pinin adını alır, VCC ya da GND) — ya da bir pini
**Etiket** ile adına göre bir nete bağlayın, ya da sağ tıklayıp GND ve +5V'ye bağlayın —
sonra **Karta Yerleştir**; önce hangi hazır kartın kullanılacağını sorar: devreniz
geniş bir kartta ve ondan küçük her boyda yerleştirilir, kablolanır ve denetlenir, ve öneri
aynı iyilikte kurulduğu en küçük karttır.
Oradan **Kart ▸
Parçaları Yeniden Diz** (`Ctrl+Shift+A`), **Kablolama ▸ Hepsini Otomatik Kablola** (`Ctrl+R`),
ardından **Dosya ▸ Dışa Aktar ▸ Montaj Rehberi…** (`Ctrl+B`). Bu akışın hiçbir yerinde KiCad yok.

Ya da bakırı kendiniz döşeyin. Kartın yanındaki araçlar döşedikleri şey olarak çizilir —
lehim boncukları, bükülmüş bir tel, kılıflı bir tel, bir parçanın üstünden kemerle geçen bir
jumper — ve üzerine gelince adlarını söyler. Bir deliğe basıp bir başkasına sürükleyin:
önizleme, daha bırakmadan, bakırın nerede başka bir nete değeceğini söyler. **Seç** aracında
bakıra basmak bir ucu, bir köşeyi ya da bütün bir düz parçayı tutup taşır.

Devre zaten varsa ilk üç adım yerine `examples/ne555-astable.net` üzerinde **Dosya ▸ KiCad'den
İçe Aktar…** (`Ctrl+I`) ile başlayın: her parça, değerinin ve KiCad footprint'inin söylediği şey
olarak tasarıma gelir; oradan sonrasını başlıktaki adımlar götürür — **Kart
Seç…**, **Karta Yerleştir**, kablolama, kontrol, montaj. Yukarıdaki ekran görüntüleri
bu sıradan çıkıyor — bkz. [`tools/screenshots.py`](./tools/screenshots.py).

### Ya da hazır bir kart açın

[On üç örnek](./examples/README.md) hem netlist hem de bitmiş kart olarak geliyor:

```sh
perfboard-studio examples/lm317-supply.perf
```

| | neyi göstermek için var |
|---|---|
| `two-led-flasher` | ilk proje — sırayla yanan iki LED, iki transistör, entegre yok |
| `night-light` | ilk proje — karanlıkta yanan bir LED; bir ışık sensörü ve tek transistör |
| `ne555-astable` | başlangıç noktası — LED yakıp söndüren bir 555 |
| `lm317-supply` | TO-220 regülatör, yani ısı kuralının ölçecek bir şeyi var |
| `lpb1-booster` | **FR-2** üzerine kurulu — pedleri kalkan pertinaks kart |
| `arduino-io-shield` | iki header; bir shield zaten büyük ölçüde budur |
| `parking-sensor` | bir Nano, mesafe sensörü, üç LED ve buzzer; simüle etmek ya da karta yüklemek için programı yanında |
| `room-thermometer` | bir Nano, DHT22 ve kabloyla bağlı bir LCD 1602; nem artınca yanan ışık ve programı yanında |
| `atmega328-relay` | ölçek: yirmi dört parça, ve bütün kurallar bir arada |
| `nano-relay` | KiCad netlist'inden gerçek parçalar — başlıklarındaki bir Nano, katalogdan BC547 ve 7805, pinlerde adlar, kartta etiketler |
| `led-heart` | dekoratif bir kart: bir Arduino Nano üzerinde kalp biçiminde on iki mavi LED, KiCad'den otomatik pin yeniden numaralamayla içe aktarılmış |
| `led-heart-555` | mikrodenetleyicisiz ve pille çalışan: hız potansiyometresi ve sürgülü güç anahtarıyla kalp biçiminde on kırmızı LED'i sırayla yakan 555 + CD4017 |
| `relay-and-supply` | birden çok kart: röle sürücüsü ve besleme kartı iki kartta, bir kabloyla bağlı, tek sistem olarak denetlenir |

On üçü de eksiksiz kablolanıyor, LVS'te şemalarıyla örtüşüyor ve hiçbir DRC hatası
taşımıyor — `tests/test_examples.py` bunu her commit'te doğruluyor.

### Bir ajandan

MCP sunucusu birebir aynı komut veri yolunu sürer, dolayısıyla geri alma her ikisinde de
çalışır:

```sh
claude mcp add perfboard-studio -- uvx --from "perfboard-studio[mcp]" perfboard-studio-mcp
```

Önceden bir şey kurmak gerekmiyor — `uvx` paketi kendi önbelleğine indiriyor. Klondan
çalışırken `pip install -e ".[mcp]"` ve ardından
`claude mcp add perfboard-studio -- perfboard-studio-mcp`. 0.22.0'dan itibaren kurulan
uygulama da Python'suz olarak aynı sunucu: Windows'ta `perfboard-studio-cli.exe --mcp`;
her platformdaki yolu docs/MCP.md'de.

74 tool, ve her delik insanların perfboard'dan bahsederken kullandığı adresle
(`A1`, `C7`, `AC12`) — breadboard'da ise tahtanın bastığı gibi (`e12`, `T+12`) — hiçbir
yerde ham koordinat yok; bitmiş kartı CAD programına veya PCB üreticisine teslim eden
`export_step` ve `export_gerber` de dahil. Tool listesi, diğer istemcilerin
istediği JSON yapılandırması ve kurulumun geri kalanı için [docs/MCP.md](./docs/MCP.md).

### Headless

Kartı 2D, 3D ve 1:1 PDF olarak render eder; şemayı SVG, PDF ve PNG olarak, STEP modelini
ve montaj rehberini yazar; DRC ve LVS çalıştırır, süreleri yazdırır — ekran gerekmeden. Görsel çıktının CI'da sınandığı yol budur ve bir render değişikliğinin bir
şeyi kırmadığını doğrulamanın en hızlı yoludur:

```sh
python -m perfboard_studio.ui.main --headless tools/diffcheck/golden/dense.perf
```

Şema, çizime göre kesilmiş bir sayfaya yazılır. `--page-size A4` (ya da `A3`) onu bunun yerine
o ISO sayfasına gerçek ölçekte çerçeveler; `--title-block` ise belgenin adını, uygulamanın
sürümünü ve bugünün tarihini taşıyan bir başlık bloğu ekler:

```sh
python -m perfboard_studio.ui.main --headless --page-size A4 --title-block board.perf
```

## Nasıl kurulmuş

Doküman **değişmezdir (immutable)** ve her mutasyon tek bir veri yolundan geçen bir
komuttur — insan ve ajanın karıştığı bir oturumda geri almayı çalıştıran şey budur.
Motor **saftır**: saat yok, RNG yok, dosya sistemi yok, `ui/` altında olmayan hiçbir yerde
Qt veya VTK yok. Yerleştiricinin tavlama (annealing) algoritması tohumludur (seeded);
aynı doküman ve aynı tohum aynı kartı verir.

Bu saflık süs değil, taşıyıcı bir kolondur. Buradaki Python motoru `packages/` içinde
duran TypeScript motorunun bir portudur ve kabul kriteri hiçbir zaman "testler geçiyor"
değil, "yerine geçtiği implementasyonla bayt bayt aynı sonucu üretiyor" olmuştur —
`tools/diffcheck/` altındaki golden fixture'lar, son IEEE-754 double'a kadar.

```
src/perfboard_studio/            motor: doküman modeli, komut veri yolu, bağlantısallık,
                           router, autorouter, yerleştirici, ERC, DRC, LVS, kalıcılık
src/perfboard_studio/guide.py    lehimleme rehberi; HTML/CSV/JSON için guide_export.py
src/perfboard_studio/schematic.py  şema sayfası, biri çizene kadar netlist'ten çizilir; PDF
                           ve PNG'nin üretildiği SVG için schematic_export.py
src/perfboard_studio/schsymbols.py  her parçanın şemadaki çizimi, döndürülmeden
src/perfboard_studio/simulation.py  kartın ya da devrenin çalıştırılması: modeller simparts.py,
                           çözücü simsolver.py
src/perfboard_studio/avr.py  gerçek programı çalıştıran işlemci avr.py,
                           çevresi atmega.py
src/perfboard_studio/boardfit.py hangi hazır kartın alınacağı, tasarım her birinde kurularak
src/perfboard_studio/step_export.py  STEP katıları olarak kart: DRC'nin ölçtüğü gövdeler
src/perfboard_studio/stripboard.py  bakırı baştan bağlı gelen kart; striproute.py onun üstünde
                           tasarım yapan kes-ve-bağla planlayıcısı
src/perfboard_studio/breadboard.py  breadboard'un sabit deseni, lehimsiz ya da lehimli; breadroute.py onu
                           kablolayan jumper ve ray planlayıcısı
src/perfboard_studio/parsers/    KiCad netlist içe aktarıcı; kicad_parts.py: her bileşenin hangi
                           parça olduğu ve hangi bacağının hangisi olduğu
src/perfboard_studio/ui/         Qt uygulaması: 2D editör, VTK 3D görünüm, 1:1 PDF çıktısı,
                           ve headless.py: CI'ın çıktısını denetlediği ekransız koşu
src/perfboard_studio/mcp/        MCP sunucusu (docs/MCP.md)
src/perfboard_studio/catalog.py  gerçek parçalar, adlarıyla ve veri sayfalarıyla
examples/                  içe aktarılacak netlist'ler ve çıktıkları kartlar
tests/                     ~8400 test; motor mypy --strict temiz
packages/                  Python portunun karşısında kanıtlandığı referans olarak
                           saklanan orijinal TypeScript motoru
```

61 adet THT footprint **sayısal parametrelerden üretilir**, hazır varlık olarak
gelmez. Bir parçayı 2D'de çizen spec, 3D'de gövdesini extrude eden spec ile aynıdır;
dolayısıyla ikisi birbiriyle çelişemez, ve kimsenin modelini çizmediği bir parça da yine
eksiksiz bir parçadır.

**3D görünüm, KiCad'de modeli olan kılıfların gerçek şeklini ödünç alır** — tırnağı ve
vida deliğiyle bir TO-220, bacakları ızgaraya açılmış bir TO-92, vidalarında yarıkları olan
bir klemens — çünkü bir çaptan ve bir yükseklikten üretilen bir potansiyometre, üstüne çubuk
takılmış bir diskten ibarettir. Yalnızca kartın üstünde kalan şekil ödünç alınır: deliklerden
geçen bacaklar *sizin* kartınızın kalınlığına göre çizilir, gövde rengini bu projenin kendi
tablosundan alır, ve modeli olmayan her parça eskisi gibi çizilir. **Bu mesh'ler, bu reponun
Apache-2.0 olmayan tek parçasıdır** — bkz. [Lisans](#lisans).

**61'in içinde olmayan bir parça kurulmaz, tarif edilir.** *Özel Parça…* bir pin ızgarası
ve üç ölçü ister, karşılığında bunları kendi taşıyan bir kimlik verir:
`box-4x2-p1-r3-15x10x8` dört çarpı iki pinlik bir ızgara, sıralar arası üç delik,
15 × 10 × 8 mm gövde demektir. Hiçbir yere bir şey kaydedilmez — kimliğin kendisi tanımdır
— dolayısıyla başka kimsede olmayan bir parçayı kullanan bir kart, karşı tarafta da aynı
parçayla açılır: kurulacak bir kütüphane ve kaybolacak bir dosya yoktur. Yüzey montaj bir
çip de aynı biçimde tarif edilir: `adp-soic-8`, yerini tuttuğu DIP-8 gibi numaralanmış, DIP
adaptörü üzerinde bir SOIC-8'dir; bir KiCad netlist'indeki SOIC, SSOP, TSSOP ve MSOP
footprint'leri de böyle gelir.

## Nereye gidiyor

Biten: editör, kütüphane, bağlantısallık ve LVS, DRC, router ve yerleştirme
optimizasyonu, sürükleyerek çizilip taşınan bakır, her nete kendi yüzü verilen iki yüzlü
kablolama, tasarım üzerinde kurularak seçilen hazır kart, render edilmiş adım
görselleri, 1:1 tel çizimleri, montaj oynatması ve kaldığınız yeri tutmasıyla montaj
rehberi, 1:1 PDF çıktısı, kutusunu çizmek için kartın STEP modeli, tel tel çizilip düzenlenen, T ve etiketleriyle şema
paneli ve yanındaki sayfa dışa aktarımı, aralarında tek bir seçimle yan yana kart, şema ve
3D, pin adları kartta basılan gerçek parça kataloğu, üzerinde ne varsa o olarak çizilen pin
başlıklarındaki modüller, karta yazılan etiketler, parça parça okunan KiCad netlist'leri,
kütüphanede olmayan parçaların kendi ölçüleriyle tarif edilmesi, karta tellerle bağlanan
panel parçaları, lehimsiz breadboard'lar — devre önce onda denenip sonra perfboard'a
taşınır ya da lehimlenebilir bir breadboard'a delik delik lehimlenir —,
çökme kurtarma, MCP
sunucusu, TR/EN/ZH yerelleştirme, bir `v*` etiketiyle çalışan üç platformluk paketleme, ve
yeni sürümü haber verip indiren güncelleme denetimi
(**Yardım ▸ Güncellemeleri Denetle…**; indirdiğini sürümün `SHA256SUMS` dosyasıyla
doğrular, Windows'ta da **Kur ve Yeniden Başlat** onu sistemin kendi onay penceresinin
ardından kurar — sizin tıklamanız olmadan hiçbir şey çalışmaz).

Sırada, proje planının koyduğu sırayla:

- **Dogfood montajı (M5).** Birinin, üretilmiş bir rehberi takip ederek gerçek bir kart
  lehimlemesi gerekiyor. Bu olana kadar bu sayfadaki her iddia, çalışan bir devre
  hakkında değil, yazılım hakkında bir iddiadır. Bu liste içinde bir yabancının proje
  için yapabileceği tek şey de bu — [bunun için bir issue şablonu var](./.github/ISSUE_TEMPLATE/board_i_could_not_build.yml).
- **macOS'ta imzalama.** Windows kurulum paketi 0.26.0'dan itibaren imzalı; disk görüntüsü
  henüz notarize edilmedi, o yüzden ilk açılışta hâlâ uyarı veriyor ve release notları bunun nasıl
  aşılacağını yazıyor.

## Geri kalan her şeyin yazılı olduğu yer

| | |
|---|---|
| [docs/MCP.md](./docs/MCP.md) | 74 MCP tool'u, her birinin neden var olduğu gerekçesiyle gruplanmış hâlde, ve Claude Code, Claude Desktop, Cursor ile Antigravity için istemci ayarları (yalnızca İngilizce) |
| [docs/FIRST_BOARD.md](./docs/FIRST_BOARD.md) | ilk kartınız: 555 flaşör, Ana Sayfa'dan montaj rehberine, her adım için bir resimle (yalnızca İngilizce) |
| [examples/README.md](./examples/README.md) | her örnek kartın neyi göstermek için orada olduğu (yalnızca İngilizce) |
| [CHANGELOG.md](./CHANGELOG.md) | her sürüm, ve yayınlanmamış bir yapının bir sonrakine doğru ne biriktirdiği (yalnızca İngilizce) |
| [docs/RELEASING.md](./docs/RELEASING.md) | etiket ritüeli, ve `release.yml`'in ondan üç platformda ne ürettiği (yalnızca İngilizce) |
| [docs/prior-art.md](./docs/prior-art.md) | bu alanda hâlihazırda var olan araçlar, ve bu projenin onlara karşı koruduğu lisans sınırı (yalnızca İngilizce) |
| [CONTRIBUTING.md](./CONTRIBUTING.md) | test paketinin çalıştırılması, hangi kontrollerin kapı hangilerinin rapor olduğu (yalnızca İngilizce) |
| [SECURITY.md](./SECURITY.md) · [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md) | güvenlik açığı bildirimi, ve burada insanlardan beklenen davranış (yalnızca İngilizce) |
| [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) | kodun neden bu şekilde olduğu, her karar kendi bölümünde; bir şeyi değiştirmek üzere olan bir insan için buradaki en faydalı belge (yalnızca İngilizce) |

## Katkı

Issue ve pull request'ler memnuniyetle karşılanır. Önce [CONTRIBUTING.md](./CONTRIBUTING.md)
dosyasını okuyun — test paketinin nasıl çalıştırıldığını, hangi kontrollerin kapı olup
hangilerinin olmadığını, ve burada çoğu projeden daha çok önem taşıyan bir lisans sınırını
anlatıyor: **bu alandaki GPL lisanslı araçların kaynak kodunu okumayın ve port etmeyin.**
Perfboard Studio onlara karşı clean-room geliştirilmiştir ve bunun böyle kalması gerekiyor.
Kayıt [docs/prior-art.md](./docs/prior-art.md) içinde.

## Lisans

**Kod Apache-2.0'dır.** Bkz. [LICENSE](./LICENSE) ve [NOTICE](./NOTICE).

**`src/perfboard_studio/ui/models/` içindeki 3D kılıf mesh'leri CC-BY-SA 4.0'dır**, çünkü
[KiCad packages3D kütüphanesinden](https://gitlab.com/kicad/libraries/kicad-packages3D)
türetildiler. Bu dağıtımın Apache-2.0 olmayan tek parçası onlar, ve o klasörde kendi
[LICENSE](./src/perfboard_studio/ui/models/LICENSE) ve
[NOTICE.md](./src/perfboard_studio/ui/models/NOTICE.md) dosyalarını taşıyorlar.

İnsanların gerçekten sorduğu iki soru:

- **Tasarladığım bir kartı etkiler mi?** Hayır. KiCad'in lisansında tam da bunun için bir
  istisna var: kütüphaneyle yapılan tasarımlar ve onlardan üretilen dosyalar kapsam dışında.
  `.perf` dosyanız, şemanız, montaj rehberiniz ve tezgâhınızdaki kart sizindir, istediğiniz
  koşullarla. KiCad'in kendisini kullanan herkesle aynı durum.
- **Bir fork'u, ya da dağıttığım bir derlemeyi etkiler mi?** Yalnızca o klasörü, ve yalnızca
  olağan CC-BY-SA biçimiyle: `LICENSE` ve `NOTICE.md` dosyalarını onunla birlikte tutun.
  Ağacın geri kalanı Apache-2.0 kalır. Mesh'leri kendiniz üretmeyi tercih ederseniz
  `tools/import_kicad_models.py` onları bir KiCad kurulumundan yeniden üretir, ve onları
  silmenin şekillerden başka bir bedeli yok — her parça kendi üretilmiş gövdesine geri döner.
