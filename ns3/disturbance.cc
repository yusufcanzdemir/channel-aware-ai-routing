#include "disturbance.h"

#include "ns3/applications-module.h"
#include "ns3/mobility-module.h"

#include <algorithm>
#include <fstream>
#include <iostream>
#include <sstream>

namespace ns3
{

// Ek vericilerin çerçeveleri için yerel deneysel EtherType (yoklamalardan farklı);
// ana düğümlerde bu protokolü dinleyen kimse yok, çerçeveler sadece kanalı meşgul eder
static const uint16_t kNoiseProtocol = 0x88B6;
static const uint16_t kCrossPort = 10; // tıkanıklık akışları (metriklere girmez)

bool
Disturbance::IsDisturbance(const std::string& scenario)
{
    return scenario == "interference" || scenario == "jamming" || scenario == "nodefail" ||
           scenario == "congestion" || scenario == "mixed";
}

Disturbance::Disturbance(const std::string& scenario,
                         NodeContainer nodes,
                         NetDeviceContainer devices,
                         double spacing,
                         uint32_t gridWidth,
                         double start,
                         double stop)
    : m_scenario(scenario),
      m_nodes(nodes),
      m_devices(devices),
      m_spacing(spacing),
      m_gridWidth(gridWidth),
      m_start(start),
      m_stop(stop)
{
    m_rng = CreateObject<UniformRandomVariable>();
    m_rng->SetStream(1100);
}

void
Disturbance::SetCenter(Vector center)
{
    m_center = center;
    m_hasCenter = true;
}

void
Disturbance::InstallRadios(WifiHelper& wifi, YansWifiPhyHelper& phy, WifiMacHelper& mac)
{
    std::vector<Vector> pos;
    uint32_t rows = (m_nodes.GetN() + m_gridWidth - 1) / m_gridWidth;
    // Izgaranın orta noktası (4x4'te düğüm 5, 6, 9, 10'un ortası)
    double cx = m_hasCenter ? m_center.x : (m_gridWidth - 1) * m_spacing / 2.0;
    double cy = m_hasCenter ? m_center.y : (rows - 1) * m_spacing / 2.0;
    if (m_scenario == "interference")
    {
        // Orta bölgenin etrafına üç verici: bölgedeki linkleri meşgul eder
        pos = {Vector(cx - 0.4 * m_spacing, cy, 0), Vector(cx + 0.4 * m_spacing, cy, 0),
               Vector(cx, cy + 0.4 * m_spacing, 0)};
    }
    else if (m_scenario == "jamming")
    {
        pos = {Vector(cx, cy, 0)};
    }
    else if (m_scenario == "mixed")
    {
        // 0-2: girişim kaynakları (interference ile aynı yerler), 3: jammer (merkez)
        pos = {Vector(cx - 0.4 * m_spacing, cy, 0), Vector(cx + 0.4 * m_spacing, cy, 0),
               Vector(cx, cy + 0.4 * m_spacing, 0), Vector(cx, cy, 0)};
    }
    m_extraPos = pos;
    if (pos.empty())
    {
        return;
    }
    m_extra.Create(pos.size());
    MobilityHelper mobility;
    Ptr<ListPositionAllocator> alloc = CreateObject<ListPositionAllocator>();
    for (const auto& p : pos)
    {
        alloc->Add(p);
    }
    mobility.SetPositionAllocator(alloc);
    mobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    mobility.Install(m_extra);
    m_extraDevs = wifi.Install(phy, mac, m_extra);
    if (m_scenario == "jamming" || m_scenario == "mixed")
    {
        // Jammer daha güçlü: 20 dBm ile ~69 m'ye kadar algılanır (normal düğüm ~51 m)
        uint32_t j = m_scenario == "jamming" ? 0 : 3;
        Ptr<WifiPhy> jphy = DynamicCast<WifiNetDevice>(m_extraDevs.Get(j))->GetPhy();
        jphy->SetTxPowerStart(20.0);
        jphy->SetTxPowerEnd(20.0);
    }
}

void
Disturbance::Emit(uint32_t k,
                  double onStart,
                  double onEnd,
                  double rateStart,
                  double rateEnd,
                  uint32_t size)
{
    double now = Simulator::Now().GetSeconds();
    if (now >= onEnd || now >= m_stop)
    {
        return;
    }
    m_extraDevs.Get(k)->Send(Create<Packet>(size), Mac48Address::GetBroadcast(), kNoiseProtocol);
    // Hız açık kalma süresi boyunca rateStart'tan rateEnd'e doğrusal artar
    double frac = (now - onStart) / std::max(onEnd - onStart, 1e-9);
    double rate = rateStart + (rateEnd - rateStart) * frac;
    Simulator::Schedule(Seconds(1.0 / rate), &Disturbance::Emit, this, k, onStart, onEnd,
                        rateStart, rateEnd, size);
}

// Kanal algılama menzilleri (16 dBm, log-distance üs 3, eşik -82 dBm): normal düğüm ve
// girişim kaynakları ~51 m, 20 dBm'lik jammer ~69 m. Etkilenen düğüm listesi için kullanılır.
static const double kNodeRange = 51.0;
static const double kJammerRange = 69.0;

std::vector<uint32_t>
Disturbance::NodesNear(Vector p, double range) const
{
    std::vector<uint32_t> out;
    for (uint32_t i = 0; i < m_nodes.GetN(); ++i)
    {
        Vector q = m_nodes.Get(i)->GetObject<MobilityModel>()->GetPosition();
        if (CalculateDistance(p, q) <= range)
        {
            out.push_back(i);
        }
    }
    return out;
}

std::vector<uint32_t>
Disturbance::NonEndpoints() const
{
    std::vector<uint32_t> candidates;
    for (uint32_t i = 0; i < m_nodes.GetN(); ++i)
    {
        bool endpoint = false;
        for (const auto& f : m_flows)
        {
            endpoint = endpoint || f.first == i || f.second == i;
        }
        if (!endpoint)
        {
            candidates.push_back(i);
        }
    }
    return candidates;
}

void
Disturbance::AddInterference(uint32_t k, double t, double end)
{
    // Açıkken hız 20'den 150 çerçeve/s'ye çıkar (500 bayt; 1 Mbps'te kanalın ~%65'i)
    Simulator::Schedule(Seconds(t), &Disturbance::Emit, this, k, t, end, 20.0, 150.0, 500u);
    std::ostringstream os;
    os.precision(1);
    os << std::fixed << "girisim kaynagi " << k << ": " << t << "-" << end << " s";
    m_plan.push_back(os.str());
    m_events.push_back({"interference", t, end, NodesNear(m_extraPos[k], kNodeRange)});
}

void
Disturbance::AddJamming(uint32_t k, double t, double end)
{
    // 1000 baytlık çerçeve her 9 ms'de bir: kanal saldırı boyunca neredeyse hep dolu
    Simulator::Schedule(Seconds(t), &Disturbance::Emit, this, k, t, end, 111.0, 111.0, 1000u);
    std::ostringstream os;
    os.precision(1);
    os << std::fixed << "jammer saldirisi: " << t << "-" << end << " s";
    m_plan.push_back(os.str());
    m_events.push_back({"jamming", t, end, NodesNear(m_extraPos[k], kJammerRange)});
}

void
Disturbance::AddNodeFail(uint32_t node, double t, double end)
{
    Ptr<WifiPhy> phy = DynamicCast<WifiNetDevice>(m_devices.Get(node))->GetPhy();
    Simulator::Schedule(Seconds(t), &WifiPhy::SetOffMode, phy);
    Simulator::Schedule(Seconds(end), &WifiPhy::ResumeFromOff, phy);
    std::ostringstream os;
    os.precision(1);
    os << std::fixed << "dugum " << node << " arizali: " << t << "-" << end << " s";
    m_plan.push_back(os.str());
    m_events.push_back({"nodefail", t, end, {node}});
}

void
Disturbance::AddCrossFlow(Ipv4InterfaceContainer& interfaces,
                          uint32_t src,
                          uint32_t dst,
                          double t,
                          double end)
{
    if (m_hasSink.empty())
    {
        m_hasSink.assign(m_nodes.GetN(), false);
    }
    if (!m_hasSink[dst])
    {
        PacketSinkHelper sink("ns3::UdpSocketFactory",
                              InetSocketAddress(Ipv4Address::GetAny(), kCrossPort));
        sink.Install(m_nodes.Get(dst)).Start(Seconds(0.0));
        m_hasSink[dst] = true;
    }
    OnOffHelper onoff("ns3::UdpSocketFactory",
                      InetSocketAddress(interfaces.GetAddress(dst), kCrossPort));
    onoff.SetAttribute("OnTime", StringValue("ns3::ConstantRandomVariable[Constant=1]"));
    onoff.SetAttribute("OffTime", StringValue("ns3::ConstantRandomVariable[Constant=0]"));
    onoff.SetAttribute("DataRate", StringValue("96kbps"));
    onoff.SetAttribute("PacketSize", UintegerValue(512));
    ApplicationContainer app = onoff.Install(m_nodes.Get(src));
    app.Start(Seconds(t));
    app.Stop(Seconds(end));
    std::ostringstream os;
    os.precision(1);
    os << std::fixed << "arka plan akisi " << src << " -> " << dst << ": " << t << "-" << end
       << " s";
    m_plan.push_back(os.str());
}

void
Disturbance::Schedule(Ipv4InterfaceContainer interfaces,
                      std::vector<std::pair<uint32_t, uint32_t>> flows)
{
    m_flows = flows;

    // Not: Eski dört senaryoda rastgele sayıların çekiliş sırası değiştirilmedi; aynı seed
    // önceki deneylerle birebir aynı bozulmayı üretir.
    if (m_scenario == "interference")
    {
        // Her verici için ardışık açık/kapalı dönemler: kapalı 10-25 s, açık 8-20 s
        for (uint32_t k = 0; k < m_extra.GetN(); ++k)
        {
            double t = m_start + m_rng->GetValue(0.0, 10.0);
            while (t < m_stop)
            {
                double on = m_rng->GetValue(8.0, 20.0);
                double end = std::min(t + on, m_stop);
                AddInterference(k, t, end);
                t = end + m_rng->GetValue(10.0, 25.0);
            }
        }
    }
    else if (m_scenario == "jamming")
    {
        // İki saldırı: ilki trafiğin ilk yarısında, ikincisi ikinci yarısında; 8-15 s
        double mid = (m_start + m_stop) / 2.0;
        for (int a = 0; a < 2; ++a)
        {
            double lo = a == 0 ? m_start + 5.0 : mid;
            double hi = a == 0 ? mid - 15.0 : m_stop - 15.0;
            double t = m_rng->GetValue(lo, std::max(lo, hi));
            double end = t + m_rng->GetValue(8.0, 15.0);
            AddJamming(0, t, end);
        }
    }
    else if (m_scenario == "nodefail")
    {
        // Kaynak ve hedef olmayan düğümler arasından 3 tanesi rastgele seçilir
        std::vector<uint32_t> candidates = NonEndpoints();
        for (int k = 0; k < 3 && !candidates.empty(); ++k)
        {
            uint32_t idx = m_rng->GetInteger(0, candidates.size() - 1);
            uint32_t node = candidates[idx];
            candidates.erase(candidates.begin() + idx);
            double t = m_rng->GetValue(m_start + 5.0, m_stop - 25.0);
            double end = t + m_rng->GetValue(10.0, 25.0);
            AddNodeFail(node, t, end);
        }
    }
    else if (m_scenario == "congestion")
    {
        // 3 arka plan akışı: rastgele kaynak-hedef, 96 kbps, rastgele 20-40 s'lik dönem
        for (int k = 0; k < 3; ++k)
        {
            uint32_t src = m_rng->GetInteger(0, m_nodes.GetN() - 1);
            uint32_t dst = m_rng->GetInteger(0, m_nodes.GetN() - 2);
            if (dst >= src)
            {
                dst++; // kaynak ile hedef farklı olsun
            }
            double t = m_rng->GetValue(m_start + 5.0, m_stop - 40.0);
            double end = std::min(t + m_rng->GetValue(20.0, 40.0), m_stop);
            AddCrossFlow(interfaces, src, dst, t, end);
            m_events.push_back({"congestion", t, end, {src, dst}});
        }
    }
    else if (m_scenario == "mixed")
    {
        ScheduleMixed(interfaces);
    }
}

void
Disturbance::SetFadingModel(Ptr<SlowFadingLossModel> model)
{
    m_fading = model;
}

void
Disturbance::ScheduleMixed(Ipv4InterfaceContainer interfaces)
{
    NS_ABORT_MSG_IF(!m_fading, "mixed senaryosu kanal modeli (SetFadingModel) ister");
    // Beş olay türü sırayla, her turda karışık sırada: türler dengeli dağılır
    const std::vector<std::string> kTypes = {"obstacle", "interference", "jamming", "nodefail",
                                             "congestion"};
    std::vector<std::string> bag;
    std::vector<uint32_t> candidates = NonEndpoints();
    double obstacleDur = m_fading->GetEventDuration().GetSeconds(); // 10 + 5 + 10 = 25 s

    // İlk olaydan önce 10-20 s normal dönem (model "normal"i de görsün)
    double t = m_start + m_rng->GetValue(10.0, 20.0);
    while (true)
    {
        if (bag.empty())
        {
            bag = kTypes;
            // Fisher-Yates karıştırma (seed'e bağlı)
            for (uint32_t i = bag.size() - 1; i > 0; --i)
            {
                std::swap(bag[i], bag[m_rng->GetInteger(0, i)]);
            }
        }
        std::string type = bag.back();
        bag.pop_back();

        double dur = 0.0;
        if (type == "obstacle")
        {
            dur = obstacleDur;
        }
        else if (type == "interference")
        {
            dur = m_rng->GetValue(15.0, 25.0);
        }
        else if (type == "jamming")
        {
            dur = m_rng->GetValue(8.0, 15.0);
        }
        else if (type == "nodefail")
        {
            dur = m_rng->GetValue(10.0, 25.0);
        }
        else
        {
            dur = m_rng->GetValue(20.0, 35.0);
        }
        double end = t + dur;
        if (end > m_stop)
        {
            break;
        }

        if (type == "obstacle")
        {
            // Akış ucu olmayan bir düğümün bütün komşu linklerinde 7-11 dB'lik engel
            uint32_t node = candidates[m_rng->GetInteger(0, candidates.size() - 1)];
            double depth = m_rng->GetValue(7.0, 11.0);
            Vector p = m_nodes.Get(node)->GetObject<MobilityModel>()->GetPosition();
            std::vector<uint32_t> affected = {node};
            for (uint32_t nb : NodesNear(p, kNodeRange))
            {
                if (nb != node)
                {
                    m_fading->AddScheduledEvent(node, nb, Seconds(t), depth);
                    affected.push_back(nb);
                }
            }
            std::ostringstream os;
            os.precision(1);
            os << std::fixed << "engel: dugum " << node << " (" << depth << " dB): " << t << "-"
               << end << " s";
            m_plan.push_back(os.str());
            m_events.push_back({"obstacle", t, end, affected});
        }
        else if (type == "interference")
        {
            // 2 ya da 3 girişim kaynağı aynı anda açılır; etki alanları birleştirilir
            uint32_t n = m_rng->GetInteger(2, 3);
            std::vector<uint32_t> affected;
            for (uint32_t k = 0; k < n; ++k)
            {
                Simulator::Schedule(Seconds(t), &Disturbance::Emit, this, k, t, end, 20.0, 150.0,
                                    500u);
                for (uint32_t i : NodesNear(m_extraPos[k], kNodeRange))
                {
                    if (std::find(affected.begin(), affected.end(), i) == affected.end())
                    {
                        affected.push_back(i);
                    }
                }
            }
            std::sort(affected.begin(), affected.end());
            std::ostringstream os;
            os.precision(1);
            os << std::fixed << "girisim (" << n << " kaynak): " << t << "-" << end << " s";
            m_plan.push_back(os.str());
            m_events.push_back({"interference", t, end, affected});
        }
        else if (type == "jamming")
        {
            AddJamming(3, t, end);
        }
        else if (type == "nodefail")
        {
            AddNodeFail(candidates[m_rng->GetInteger(0, candidates.size() - 1)], t, end);
        }
        else
        {
            // 3 arka plan akışı aynı anda; etkilenen düğümler: akışların uçları
            std::vector<uint32_t> affected;
            for (int k = 0; k < 3; ++k)
            {
                uint32_t src = m_rng->GetInteger(0, m_nodes.GetN() - 1);
                uint32_t dst = m_rng->GetInteger(0, m_nodes.GetN() - 2);
                if (dst >= src)
                {
                    dst++;
                }
                AddCrossFlow(interfaces, src, dst, t, end);
                affected.push_back(src);
                affected.push_back(dst);
            }
            // Aynı düğüm iki akışın ucu olabilir: listede bir kez görünsün
            std::sort(affected.begin(), affected.end());
            affected.erase(std::unique(affected.begin(), affected.end()), affected.end());
            m_events.push_back({"congestion", t, end, affected});
        }

        // Olaylar arasında 10-25 s normal dönem: ağ toparlansın, "normal" örnek birikmesi
        t = end + m_rng->GetValue(10.0, 25.0);
    }
}

Diagnosis
Disturbance::TruthAt(double t) const
{
    Diagnosis d;
    for (const auto& e : m_events)
    {
        if (t > e.start && t <= e.end)
        {
            d.type = e.type;
            d.nodes = e.nodes;
        }
    }
    return d;
}

void
Disturbance::WriteEventsCsv(const std::string& path,
                            const std::string& routing,
                            uint32_t seed) const
{
    bool newFile = !std::ifstream(path).good();
    std::ofstream csv(path, std::ios::app);
    if (!csv)
    {
        std::cerr << "UYARI: olay CSV dosyasi acilamadi: " << path << std::endl;
        return;
    }
    if (newFile)
    {
        csv << "routing,scenario,seed,type,start,end,nodes\n";
    }
    for (const auto& e : m_events)
    {
        csv << routing << "," << m_scenario << "," << seed << "," << e.type << "," << e.start
            << "," << e.end << ",";
        for (size_t i = 0; i < e.nodes.size(); ++i)
        {
            csv << (i ? ";" : "") << e.nodes[i];
        }
        csv << "\n";
    }
}

void
Disturbance::PrintPlan() const
{
    for (const auto& line : m_plan)
    {
        std::cout << "Bozulma: " << line << std::endl;
    }
}

} // namespace ns3
