// Merkezi AI yönlendirme kontrolcüsü (SDN benzeri).
//
// Her ölçüm penceresi (1 s) sonunda:
//   1) LinkMonitor'dan her yönlü linkin teslim oranı ve SNR ölçümünü alır, geçmişe ekler
//   2) Her link için önümüzdeki birkaç saniyenin teslim oranını tahmin eder
//        "linear": Python'da eğitilmiş lineer model (ml/models/linear_h3.txt)
//        "linear2": aynı, ek öznitelikler: sinyal payı (RSSI - algılama eşiği) ve ters yön
//                   linkinin ölçümleri (ml/models/linear2_h3.txt)
//        "linear*": "linear" ile başlayan her ad lineer modeldir; katsayılar
//                   ml/models/<ad>_h3.txt'den okunur, dosya hangi öznitelikleri kullandığını
//                   kendisi söyler (ör. linear3: bilginin yaşı + EWMA girdileri de var)
//        "gbm*"   : Gradient Boosting (doğrusal olmayan): küçük karar ağaçlarının toplamı,
//                   Python'da eğitilip ml/models/<ad>_h3.txt'ye düz metin olarak yazıldı
//        "last"  : tahmin yok, son ölçüm kullanılır (karşılaştırma için)
//        "ma"    : son 5 ölçümün ortalaması (karşılaştırma için)
//        "ewma"  : üstel ağırlıklı hareketli ortalama (klasik, öğrenmeyen rakip)
//        "holt"  : seviye + eğilim izleyen Holt yöntemi (klasik, öğrenmeyen rakip)
//                  Parametreleri modelle aynı veride ayarlandı (ml/tune_classic.py,
//                  ml/models/classic.txt)
//        "oracle": kâhin; rotaların uygulanacağı dönemin GERÇEK kanal durumunu kanal
//                  modelinden okur. Gerçekte imkânsızdır; "tahmin mükemmel olsaydı ne
//                  kazanırdık?" sorusunun cevabı, yani teorik üst sınır. Çarpışmaları bilmez.
//   3) Link maliyeti = 1 / (p_gidiş * p_dönüş)  (tahmine dayalı ETX: unicast veri bir yöne,
//      ACK diğer yöne gider; ikisi de başarılı olmalı). p < minPdr olan link kullanılmaz.
//   4) Her düğümden her düğüme Dijkstra ile en ucuz yolu bulur
//   5) Her düğümün Ipv4StaticRouting tablosuna "hedef -> sonraki sekme" host rotalarını yazar
//
// Kontrol döngüsü ayarları:
//   delay   : hesaplanan rotaların düğümlere uygulanma gecikmesi (s). Ölçümün kontrolcüye
//             gitmesi + hesap + rotanın geri gelmesi toplamını temsil eder. 0 = ideal kanal.
//   interval: rotaların kaç pencerede (saniyede) bir yeniden hesaplanacağı. Ölçümler her
//             pencerede geçmişe eklenmeye devam eder.
// Kontrol mesajlarının kendisi simüle edilmez (kayıpsız, ağa yük getirmez).
//
// Teşhise göre tepki (SetReactions + SetDiagnosisSource): her rota hesabında ağın o anki
// teşhisi okunur ve sorunun türüne göre maliyetler değiştirilir (ayrıntı: ApplyReactions).
//   nodefail     : arızalı düğümün linkleri kullanılmaz (tahminin düşmesi beklenmez)
//   obstacle     : engellenen düğümün linkleri 20 kat pahalı (önceden kaçınma)
//   interference : girişim/jamming bölgesine dokunan linkler 3 kat pahalı
//   congestion   : maliyet × (1 + 5 · (yük_u + yük_v)); yük = düğümün kendi gönderim süresi
//                  (kanal ölçümü). Yükü taşıyan düğümlerden kaçarak akışları dağıtır
//   probe        : girişim/jamming sürerken yoklama sıklığı yarıya iner (kanal zaten dolu)

#ifndef AI_CONTROLLER_H
#define AI_CONTROLLER_H

#include "channel-meter.h"
#include "diagnosis.h"
#include "link-monitor.h"
#include "slow-fading-loss-model.h"

#include "ns3/ipv4-address.h"
#include "ns3/ipv4-static-routing.h"
#include "ns3/net-device-container.h"
#include "ns3/node-container.h"

#include <deque>
#include <fstream>
#include <functional>
#include <set>
#include <map>
#include <string>
#include <vector>

namespace ns3
{

class AiController
{
  public:
    AiController(NodeContainer nodes,
                 NetDeviceContainer devices,
                 const std::string& predictor,
                 const std::string& modelPath,
                 double minPdr,
                 double delay = 0.0,
                 uint32_t interval = 1);

    // İdeal kontrol düzlemi: LinkMonitor her pencere sonunda bunu çağırır
    // (ölçümler anında gelir, rotalar doğrudan ya da --aiDelay kadar sonra yazılır)
    void OnWindow(const std::vector<LinkMonitor::Record>& window);

    // Gerçekçi kontrol düzlemi (InbandControl) için: ölçümleri geçmişe ekler ve yeni
    // rota tablosunu [src * n + dst] -> sonraki sekme olarak döndürür, YAZMAZ
    std::vector<int> ProcessWindow(const std::vector<LinkMonitor::Record>& window);
    // Gerçekçi düzlemde bir sonraki ProcessWindow'dan önce çağrılır: her düğümün
    // kontrolcüdeki son raporunun yaşı (pencere; hiç rapor yoksa kAgeCap) ve ölçüm
    // penceresinin bitiş zamanı. İdeal düzlemde yaşlar hep 0'dır.
    void SetReportAges(const std::vector<uint32_t>& ageByNode, double windowEnd);
    // Tek bir düğümün rota satırını (hedef -> sonraki sekme, -1: yok) tablosuna yazar.
    // Gerçekçi modda rota güncellemesi paketi düğüme ulaştığında çağrılır.
    void InstallNodeRoutes(uint32_t src, const std::vector<int>& row);
    uint32_t GetN() const;

    // Kâhin için: kanal modeli (yoksa sönümleme yok) ve sönümlemesiz alınan güç
    // nominalRxDbm[tx * n + rx] (mesafe kaybından)
    void SetOracle(Ptr<SlowFadingLossModel> fading, std::vector<double> nominalRxDbm);

    // Doğrulama için: her pencerede her linkin öznitelikleri ve tahmini bu dosyaya yazılır
    void SetDebugCsv(const std::string& path);

    // Eğitim verisi için: her rota hesabında, kontrolcünün GÖRDÜĞÜ veriden hesaplanan
    // bütün öznitelikler (modelin kullanmadıkları dahil) bu dosyaya yazılır. Python bunu
    // linkin gerçek gelecekteki teslim oranıyla (link CSV) eşleyip modeli eğitir. Böylece
    // eğitimdeki girdiler simülasyondakilerle birebir aynı olur (bayat/eksik bilgi dahil).
    void SetTrainCsv(const std::string& path);

    // Link maliyeti türü:
    //   "etx": 1 / (p_gidiş · p_dönüş)                    (beklenen iletim sayısı, varsayılan)
    //   "ett": ETX · txTime + ölçülen gecikme (s)         (beklenen iletim süresi + kuyruk/kanal
    //          bekleme; yol maliyeti saniye cinsinden toplam süre olur, güvenilirlik ile
    //          gecikmeyi birlikte dengeler)
    // txTime: bir veri paketinin bir sekmedeki iletim süresi (ACK dahil)
    // delayWeight: gecikme teriminin ağırlığı (1 = iletim süresiyle eşit önem)
    void SetCost(const std::string& mode, double txTime, double delayWeight = 1.0);

    // Simülasyon boyunca kaç kez bir (kaynak, hedef) için sonraki sekme değişti
    uint64_t GetRouteChanges() const;

    // Teşhise göre tepki: "none", "all" ya da virgüllü liste
    // (nodefail,obstacle,interference,congestion,probe)
    void SetReactions(const std::string& list);
    // Teşhis kaynağı: zaman (s) -> o anki teşhis (kâhin: Disturbance::TruthAt)
    void SetDiagnosisSource(std::function<Diagnosis(double)> source);
    // Tıkanıklık tepkisi için düğüm yükü (canlı kanal ölçümü)
    void SetChannelMeter(ChannelMeter* meter);
    // Yoklama tepkisi için (yoklama aralığını değiştirir)
    void SetLinkMonitor(LinkMonitor* monitor);
    // Hangi tepki kaç rota hesabında uygulandı (ekrana yazmak için)
    std::string GetReactionSummary() const;

  private:
    static const uint32_t kHistory = 10; // modelin baktığı geçmiş pencere sayısı
    static constexpr double kDetectDbm = -82.0;    // NS-3 algılama eşiği (dBm)
    static constexpr double kMarginUnknown = -3.0; // çerçeve duyulmadıysa varsayılan pay (dB)
    static constexpr uint32_t kAgeCap = 10;          // rapor yaşı üst sınırı (pencere)
    static constexpr double kEwmaFast = 0.6;       // öznitelik EWMA'ları (ml/models/classic.txt
    static constexpr double kEwmaSlow = 0.2;       // ile aynı hızlı α ve daha yavaş bir α)

    void LoadModel(const std::string& path);
    void PushHistory(const std::vector<LinkMonitor::Record>& window);
    // tx -> rx linkinin tahmini teslim oranı (0..1)
    double Predict(uint32_t tx, uint32_t rx);
    // Lineer modelin girdileri (Python'daki build_features ile birebir aynı):
    // linkin kendi öznitelikleri + ters yön linkinden "rev_" önekli olanlar
    std::map<std::string, double> Features(uint32_t tx, uint32_t rx) const;
    // Tek bir yönlü linkin kendi öznitelikleri
    std::map<std::string, double> OwnFeatures(uint32_t idx) const;
    // Tahmin + maliyet + Dijkstra: [src * n + dst] -> sonraki sekme (-1: rota yok)
    std::vector<int> ComputeRoutes();
    // Rota tablosunu düğümlere yazar (gecikmeli olarak da çağrılabilir)
    void InstallRoutes(std::vector<int> newNextHop);
    // Teşhise göre maliyetleri değiştirir (cost[u * n + v], inf = kullanılmaz)
    void ApplyReactions(std::vector<double>& cost);

    // Teşhise göre tepki
    std::set<std::string> m_reactions;
    std::function<Diagnosis(double)> m_diagSource;
    ChannelMeter* m_channelMeter = nullptr;
    LinkMonitor* m_linkMonitor = nullptr;
    Time m_baseProbeInterval;
    std::map<std::string, uint64_t> m_reactCount;
    static constexpr double kObstaclePenalty = 20.0; // engellenen düğümün linkleri
    static constexpr double kInterfPenalty = 3.0;    // girişim/jamming bölgesi
    static constexpr double kLoadWeight = 5.0;       // tıkanıklık: yük ağırlığı
    static constexpr double kProbeSlowdown = 2.0;    // girişim/jamming: yoklama aralığı çarpanı

    uint32_t m_n;
    std::string m_predictor;
    double m_minPdr;
    std::string m_costMode = "etx";
    double m_txTime = 0.0;
    double m_delayWeight = 1.0;
    // Linkin son birkaç penceredeki ortalama gecikmesi (s); hiç ölçüm yoksa 0
    double RecentDelay(uint32_t idx) const;
    double m_delay;
    uint32_t m_interval;
    uint32_t m_windowCount = 0;
    std::vector<Ipv4Address> m_addr;                // düğüm -> IP adresi
    std::vector<Ptr<Ipv4StaticRouting>> m_routing; // düğüm -> statik rota tablosu
    std::vector<uint32_t> m_ifIndex;               // düğüm -> Wi-Fi arayüz numarası

    // Link geçmişi [tx * n + rx]; ön taraf en yeni ölçüm
    std::vector<std::deque<double>> m_pdrHist;
    std::vector<std::deque<double>> m_snrHist;  // SNR (dB), bilinmiyorsa NaN
    std::vector<std::deque<double>> m_rssiHist; // alınan güç (dBm), bilinmiyorsa NaN
    std::vector<std::deque<double>> m_delayHist; // yoklama gecikmesi (s), bilinmiyorsa NaN
    // Düğüm başına: kontrolcüdeki raporunun yaşı (pencere), ön taraf en yeni.
    // tx -> rx linkinin ölçümünü rx raporlar, yani o linkin bilgi yaşı = rx'in rapor yaşı.
    std::vector<std::deque<double>> m_ageHist;
    std::vector<uint32_t> m_pendingAges; // bir sonraki pencere için SetReportAges'ten
    double m_windowEnd = -1.0;           // < 0: şimdiki zaman kullanılır (ideal düzlem)
    // Öznitelik olarak kullanılan EWMA'lar; tahminci ne olursa olsun her pencere güncellenir
    std::vector<double> m_ewmaFast;
    std::vector<double> m_ewmaSlow;
    // Klasik tahmincilerin link başına durumu
    std::vector<double> m_ewma;
    std::vector<double> m_level;
    std::vector<double> m_trend;
    std::vector<bool> m_started;

    double m_intercept = 0.0;
    std::map<std::string, double> m_coef;

    // Gradient Boosting modeli (tahminci adı "gbm" ile başlıyorsa)
    struct GbmNode
    {
        uint32_t feature; // karşılaştırılan öznitelik (m_gbmFeatures içindeki sıra)
        double threshold; // x[feature] <= threshold ise sola, değilse sağa
        uint32_t left;
        uint32_t right;
        bool leaf;
        double value; // yaprak değeri (öğrenme oranı dahil)
    };
    bool m_gbm = false;
    std::vector<std::string> m_gbmFeatures;
    double m_gbmBaseline = 0.0;
    std::vector<std::vector<GbmNode>> m_trees;
    void LoadGbm(std::ifstream& in, const std::string& path);
    double PredictGbm(const std::map<std::string, double>& f) const;

    std::vector<int> m_nextHop; // [src * n + dst], -1: rota yok
    uint64_t m_routeChanges = 0;
    double m_now = 0.0;

    std::ofstream m_debug;
    std::ofstream m_train;
    bool m_trainHeader = false;
    void WriteTrainRows();

    // Kâhin: rotaların geçerli olacağı dönemde gerçek beklenen teslim oranı
    double OraclePdr(uint32_t tx, uint32_t rx) const;
    Ptr<SlowFadingLossModel> m_fading;
    std::vector<double> m_nominalRx;
};

} // namespace ns3

#endif
