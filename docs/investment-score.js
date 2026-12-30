// Jediný referenční vzorek pro Investment Score v Praze, 20 let.
// Výběrové filtry v UI referenci nemění; přepočet pouze při načtení dat.
const InvestmentScore = (() => {
  const weights = [0.50, 0.25, 0.25];
  const metrics = r => [
    r.sleva_pct,
    r.hypotecni_scenare?.['20']?.irr_vlastniho_kapitalu_pct,
    r.hypotecni_scenare?.['20']?.pokryti_splatky_pct
  ];
  function eligible(r) {
    return r.kraj === 'Praha' && (r.active === 1 || r.active === true) &&
      !r.skryto && !r.kontrola && !r.duvod_vyrazeni &&
      r.vlastnictvi !== 'Družstevní' &&
      !['nesplacena','neznamo'].includes(r.anuita_stav) &&
      r.dispozice !== 'Atypický' && r.postoupeni_stav !== 'ano' &&
      !r.prizemi_text && !(r.patro != null && r.patro <= 0) &&
      !r.puda_vymery &&
      metrics(r).every(Number.isFinite) &&
      r.sleva_pct >= -50 && r.sleva_pct <= 50;
  }
  function calculate(listings) {
    const sample = listings.filter(eligible);
    const scores = new Map();
    if (sample.length < 2) return {n:sample.length, mean:[], sd:[], scores};
    const values = sample.map(metrics);
    const mean = weights.map((_,i) => values.reduce((sum,row) => sum + row[i],0)/values.length);
    const sd = weights.map((_,i) => Math.sqrt(values.reduce((sum,row) => sum + (row[i]-mean[i])**2,0)/values.length));
    // Konstantní metrika nemá rozlišovací schopnost: její příspěvek je nula.
    sample.forEach((r,j) => {
      const z = values[j].map((x,i) => sd[i] > 1e-12 ? (x-mean[i])/sd[i] : 0);
      scores.set(r.id,{z, score:z.reduce((sum,x,i) => sum + x*weights[i],0)});
    });
    return {n:sample.length, mean, sd, scores};
  }
  return {calculate, eligible};
})();
if (typeof module !== 'undefined') module.exports = InvestmentScore;
