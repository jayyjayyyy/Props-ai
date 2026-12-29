"""Betting Sim, ported into Better Bets AI.

Full-roster Monte Carlo simulators for the NFL (drive by drive), NBA (possessions and minutes) and
NHL (shifts, shots and goalies), built from free public box scores, plus Betting Sim's backtested
calibration, Underdog Flex math and Kalshi reading. Ported line for line from Betting Sim 1.20's
JavaScript and checked against it on the same data.

Full-roster pricing APIs for the UI (do not use sim.joint for these):
  bsim.sgp.price_sgp / price_game_sgp     — multi-leg SGP joints and correlation
  bsim.ladders.player_board / alt_ladder  — milestones and alt ladders, same trials
  bsim.whatif.resim                       — minutes, availability, market-blend overrides
  bsim.live.resim                         — live / halftime remaining-game re-sim
  bsim.futures.simulate                   — rest-of-season wins, playoffs, titles
"""
