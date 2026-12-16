// Düğüm başına kanal meşguliyeti ölçümü (arıza teşhisi için).
//
// Gerçek Wi-Fi kartları her kanal için "kanal meşgul süresi" ve "gönderim süresi" sayaçları
// tutar (Linux'ta `iw dev wlan0 survey dump`). Burada aynı bilgiyi NS-3'te her düğümün
// radyo durum izinden (WifiPhyStateHelper "State") 1 s'lik pencereler halinde topluyoruz:
//   busy : radyonun kanalı dolu bulduğu süre (çerçeve alıyor = RX, ya da çözemediği bir
//          sinyal yüzünden kanal dolu = CCA_BUSY), pencerenin yüzdesi olarak
//   tx   : radyonun kendisinin gönderim yaptığı süre (TX)
// Jamming ve girişimde busy belirgin artar ama linklerin SNR'ı düşmez; engelde ise tersine
// SNR düşer, busy artmaz. Teşhis modelinin bu ayrımı yapabilmesi için eklendi.
//
// Radyosu kapalı (arızalı) düğüm rapor gönderemez: pencere içinde kapalı bulunan düğümün o
// penceresi CSV'ye YAZILMAZ (kontrolcü açısından "rapor gelmedi").
//
// Canlı kullanım (teşhise göre tepki): Snapshot(t), t'de biten pencerenin değerlerini o anda
// verir. Radyo durum izi bir durumu ancak durum BİTİNCE bildirir; pencere sonunda hâlâ süren
// durum (ör. uzun bir alım) o ana kadar sayılır, iz sonradan geldiğinde aynı süre ikinci kez
// sayılmaz. Böylece canlı değerler simülasyon sonunda yazılan CSV ile aynıdır.
//
// Sadece İZLER: simülasyonun davranışını değiştirmez.

#ifndef CHANNEL_METER_H
#define CHANNEL_METER_H

#include "ns3/net-device-container.h"
#include "ns3/nstime.h"
#include "ns3/wifi-phy-state.h"

#include <string>
#include <vector>

namespace ns3
{

class ChannelMeter
{
  public:
    // window: pencere uzunluğu (s); pencereler `start`tan başlar (LinkMonitor ile hizalı)
    ChannelMeter(NetDeviceContainer devices, double start, double stop, double window);

    // Bütün pencereleri CSV'ye ekler (dosya yoksa başlık yazar).
    // Sütunlar: routing,scenario,seed,time,node,busy,tx  (time: pencerenin bitişi, s)
    void WriteCsv(const std::string& path,
                  const std::string& routing,
                  const std::string& scenario,
                  uint32_t seed) const;

    // t anında biten pencerenin düğüm başına değerleri (canlı). t pencere sınırı olmalı.
    struct Snapshot
    {
        std::vector<double> busy;  // pencerenin yüzdesi (0..1)
        std::vector<double> tx;
        std::vector<bool> silent;  // radyosu kapalı görüldü (rapor yok)
    };
    Snapshot GetSnapshot(double t);

  private:
    // t anına kadar süren (henüz izde bildirilmemiş) durumları pencerelere ekler
    void Flush(double t);
    // Radyo bir durumdan çıktığında çağrılır: [start, start + duration) aralığı o durumdaydı
    void OnState(uint32_t node, Time start, Time duration, WifiPhyState state);
    // Bir süreyi kesiştiği pencerelere paylaştırır
    void Add(std::vector<double>& bins, double t0, double t1);
    // Düğümlerin radyosu kapalı mı, düzenli aralıkla bakılır
    void CheckOff();

    NetDeviceContainer m_devices;
    double m_start;
    double m_stop;
    double m_window;
    uint32_t m_nWin;
    std::vector<std::vector<double>> m_busy; // [düğüm][pencere] saniye
    std::vector<std::vector<double>> m_tx;
    std::vector<std::vector<bool>> m_off;    // [düğüm][pencere] pencerede kapalı görüldü mü
    std::vector<double> m_accounted; // düğüm başına: bu ana kadarki süre pencerelere eklendi
    std::vector<double> m_lastEnd;   // düğüm başına: izde bildirilen son durumun bitişi
};

} // namespace ns3

#endif
