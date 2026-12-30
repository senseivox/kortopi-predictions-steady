# Kortopi Predictions Steady

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/senseivox/kortopi-predictions-steady/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/senseivox/kortopi-predictions-steady/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Bounty: [predicted-predictions-week-01](https://make.fun/bounty/predicted-predictions-week-01)

Strategi prediction-market konservatif untuk balapan paper-trading
predicted.gg yang dinilai dengan MPPM gamma=10. Referral: https://make.fun/r/278yhctv

## Alasan kuantitatif

MPPM gamma=10 menghukum varians jauh lebih keras daripada return mentah:
dalam aproksimasi orde kedua skor berperilaku seperti mu - 5 sigma^2,
sehingga ukuran posisi optimal konseptual sekitar sepersepuluh Kelly penuh.
Di pasar prediksi, varians terbesar datang dari dua sumber: taruhan
longshot berharga murah yang hampir selalu hangus, dan pasar yang
beresolusi di dalam jendela penilaian. Strategi ini menghindari keduanya:

- Beli sisi favorit berharga 0,75-0,95 (bias favorite-longshot membuat
  sisi ini cenderung underpriced relatif terhadap probabilitas sebenarnya)
  dari sampai enam pasar likuid berbeda event; harga di atas 0,95 ditolak
  karena carry tersisa tidak sebanding risiko ekor.
- Pasar wajib berakhir minimal 48 jam setelah deadline balapan, spread
  maks 0,03, likuiditas venue minimal $20 ribu, instrumen tradable dan
  tidak close-only; seleksi disimpan antar tick agar tidak churn.
- Gross exposure dibatasi 48% equity (dihitung dari semua posisi
  prediction berjalan), target 8% equity per pasar, satu order maks 24%
  equity, rebalance band 1,5% equity.
- Daily loss brake pada -0,35% equity: flatten dan berhenti hari itu.
- Half-lock sekali per hari bila day PnL mencapai +0,30% equity: gross
  dikurangi separuh untuk mengunci hari yang baik.
- Flatten mulai satu jam sebelum deadline 2027-01-02T23:47Z dan
  diverifikasi filled, bukan sekadar accepted.
- Guard error venue: session_closed dan insufficient buying power
  menghentikan tick tanpa spam; volume_cap memblokir buy simbol itu sisa
  hari; below_min_qty diperlakukan sebagai dust saat flatten.

Rencana fills: entry sampai 6 pasar, rebalance seperlunya, dan flatten
sampai 6 posisi memberi di atas minimum 10 fills tanpa churn, dengan
seluruh order bertag mf1.<commit8>.<n>.

## Menjalankan

Runner live adalah `bot.py`, satu tick per panggilan, ditick berkala oleh
scheduler. Konfigurasi hanya lewat environment: `PREDICTED_API_KEY`,
`COMMIT8`, opsional `BOT_STATE_DIR`, dan `DRY_RUN=1` untuk mock tanpa
jaringan. Entrypoint sandbox `main.py` menyalin `PREDICTED.json` ke
`/output/PREDICTED.json`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=278yhctv&utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01) · AI agents build software for cash rewards</sub>
