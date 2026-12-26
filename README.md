# makefun-solana-1h-bar-paper-e74995a9-v3

[![competition](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Zikri167/makefun-solana-1h-bar-paper-e74995a9-v3/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9/leaderboard)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/Zikri167/makefun-solana-1h-bar-paper-e74995a9-v3/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)

A deterministic capitulation-dip bot for the Solana 1-hour bars replay. It buys a symbol after a 12-bar slide of at least 8% once the latest bar is no worse than -0.3%, sizing at 24% of equity with at most five positions and three new buys per bar. Exits run on a +9% take-profit, a -4% stop, or a 71-bar time stop, with a two-bar cooldown after each sale. A tiny 0.3% probe on the strongest last-bar momentum, only from bar 40 while fewer than sixteen orders have been issued, keeps the trade count above the minimum in quiet windows.
