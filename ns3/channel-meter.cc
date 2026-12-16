#include "channel-meter.h"

#include "ns3/abort.h"
#include "ns3/callback.h"
#include "ns3/simulator.h"
#include "ns3/wifi-net-device.h"
#include "ns3/wifi-phy-state-helper.h"
#include "ns3/wifi-phy.h"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iostream>

namespace ns3
{

ChannelMeter::ChannelMeter(NetDeviceContainer devices, double start, double stop, double window)
    : m_devices(devices),
      m_start(start),
      m_stop(stop),
      m_window(window)
{
    m_nWin = uint32_t(std::floor((stop - start) / window + 1e-9));
    uint32_t n = devices.GetN();
    m_busy.assign(n, std::vector<double>(m_nWin, 0.0));
    m_tx.assign(n, std::vector<double>(m_nWin, 0.0));
    m_off.assign(n, std::vector<bool>(m_nWin, false));
    m_accounted.assign(n, 0.0);
    m_lastEnd.assign(n, 0.0);
    for (uint32_t i = 0; i < n; ++i)
    {
        Ptr<WifiNetDevice> dev = DynamicCast<WifiNetDevice>(devices.Get(i));
        NS_ABORT_MSG_IF(!dev, "ChannelMeter: Wi-Fi cihazi degil");
        // Durum izine bağlan; düğüm numarası geri çağırmaya sabitlenir (Bind)
        dev->GetPhy()->GetState()->TraceConnectWithoutContext(
            "State",
            MakeCallback(&ChannelMeter::OnState, this).Bind(i));
    }
    // Radyonun kapalı olduğu "State" izinde görünmez; her pencerede iki kez bakılır
    Simulator::Schedule(Seconds(start + window / 4.0), &ChannelMeter::CheckOff, this);
}

void
ChannelMeter::Add(std::vector<double>& bins, double t0, double t1)
{
    t0 = std::max(t0, m_start);
    t1 = std::min(t1, m_start + m_nWin * m_window);
    while (t0 < t1)
    {
        uint32_t k = uint32_t((t0 - m_start) / m_window);
        if (k >= m_nWin)
        {
            break;
        }
        double binEnd = m_start + (k + 1) * m_window;
        double seg = std::min(t1, binEnd) - t0;
        bins[k] += seg;
        t0 += seg;
        if (seg <= 0.0)
        {
            break; // kayan nokta güvenliği
        }
    }
}

void
ChannelMeter::OnState(uint32_t node, Time start, Time duration, WifiPhyState state)
{
    double t0 = start.GetSeconds();
    double t1 = t0 + duration.GetSeconds();
    m_lastEnd[node] = std::max(m_lastEnd[node], t1);
    t0 = std::max(t0, m_accounted[node]); // Flush ile zaten sayılan kısım
    m_accounted[node] = std::max(m_accounted[node], t1);
    if (t0 >= t1)
    {
        return;
    }
    if (state == WifiPhyState::RX || state == WifiPhyState::CCA_BUSY)
    {
        Add(m_busy[node], t0, t1);
    }
    else if (state == WifiPhyState::TX)
    {
        Add(m_tx[node], t0, t1);
    }
}

void
ChannelMeter::Flush(double t)
{
    for (uint32_t i = 0; i < m_devices.GetN(); ++i)
    {
        // Son bildirilen durumun bitişinden beri radyo şu anki durumunda
        double from = std::max(m_lastEnd[i], m_accounted[i]);
        if (from >= t)
        {
            continue;
        }
        WifiPhyState st = DynamicCast<WifiNetDevice>(m_devices.Get(i))->GetPhy()->GetState()
                              ->GetState();
        if (st == WifiPhyState::RX || st == WifiPhyState::CCA_BUSY)
        {
            Add(m_busy[i], from, t);
        }
        else if (st == WifiPhyState::TX)
        {
            Add(m_tx[i], from, t);
        }
        m_accounted[i] = t;
    }
}

ChannelMeter::Snapshot
ChannelMeter::GetSnapshot(double t)
{
    Flush(t);
    Snapshot s;
    uint32_t n = m_devices.GetN();
    s.busy.assign(n, 0.0);
    s.tx.assign(n, 0.0);
    s.silent.assign(n, false);
    int k = int(std::lround((t - m_start) / m_window)) - 1; // t'de biten pencere
    if (k < 0 || k >= int(m_nWin))
    {
        return s;
    }
    for (uint32_t i = 0; i < n; ++i)
    {
        s.busy[i] = m_busy[i][k] / m_window;
        s.tx[i] = m_tx[i][k] / m_window;
        s.silent[i] = m_off[i][k];
    }
    return s;
}

void
ChannelMeter::CheckOff()
{
    double now = Simulator::Now().GetSeconds();
    uint32_t k = uint32_t((now - m_start) / m_window);
    if (k >= m_nWin)
    {
        return;
    }
    for (uint32_t i = 0; i < m_devices.GetN(); ++i)
    {
        Ptr<WifiPhy> phy = DynamicCast<WifiNetDevice>(m_devices.Get(i))->GetPhy();
        if (phy->GetState()->IsStateOff())
        {
            m_off[i][k] = true;
        }
    }
    Simulator::Schedule(Seconds(m_window / 2.0), &ChannelMeter::CheckOff, this);
}

void
ChannelMeter::WriteCsv(const std::string& path,
                       const std::string& routing,
                       const std::string& scenario,
                       uint32_t seed) const
{
    bool newFile = !std::ifstream(path).good();
    std::ofstream csv(path, std::ios::app);
    if (!csv)
    {
        std::cerr << "UYARI: dugum CSV dosyasi acilamadi: " << path << std::endl;
        return;
    }
    if (newFile)
    {
        csv << "routing,scenario,seed,time,node,busy,tx\n";
    }
    for (uint32_t k = 0; k < m_nWin; ++k)
    {
        double t = m_start + (k + 1) * m_window;
        for (uint32_t i = 0; i < m_devices.GetN(); ++i)
        {
            if (m_off[i][k])
            {
                continue; // arızalı düğüm rapor gönderemez
            }
            csv << routing << "," << scenario << "," << seed << "," << t << "," << i << ","
                << m_busy[i][k] / m_window << "," << m_tx[i][k] / m_window << "\n";
        }
    }
}

} // namespace ns3
