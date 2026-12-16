// Arıza teşhisi: kontrolcünün "ağda şu an ne oluyor, nerede?" bilgisi.
//
// Teşhise göre tepki (AiController::SetReactions) bu bilgiyi kullanır. Kaynak iki türlü:
//   oracle: simülatörün kendisi (Disturbance::TruthAt): olayın türü ve etkilediği düğümler
//           kesin bilinir. "Teşhis mükemmel olsaydı tepki ne kazandırırdı?" (üst sınır)
//   model : eğitilmiş teşhis modeli (aşama 2)

#ifndef DIAGNOSIS_H
#define DIAGNOSIS_H

#include <cstdint>
#include <string>
#include <vector>

namespace ns3
{

struct Diagnosis
{
    // normal | obstacle | interference | jamming | nodefail | congestion
    std::string type = "normal";
    // Sorunun yeri: nodefail -> arızalı düğüm(ler); obstacle -> ilk eleman engellenen düğüm;
    // interference/jamming -> kanalı dolu bölgedeki düğümler; congestion -> boş olabilir
    // (tepki yükü kanal ölçümünden okur)
    std::vector<uint32_t> nodes;
};

} // namespace ns3

#endif
